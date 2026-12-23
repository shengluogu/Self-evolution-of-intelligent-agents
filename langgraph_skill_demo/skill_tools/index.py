"""Exact cosine index with a disposable on-disk embedding cache."""
from __future__ import annotations

import os
import json
import sqlite3
import warnings
from functools import lru_cache
from pathlib import Path
from threading import RLock

from skill_tools import store
from skill_tools.schemas import Skill

MODEL = Path(__file__).resolve().parents[1] / "data" / "skill-model"
SEARCH_K, SAVE_K = 10, 5
SUMMARY_BYTES, SAVE_BYTES = 1500, 3000
_lock = RLock()


def prompt_rows(skills, fields, budget):
    """Bound the serialized skills array without cutting individual records."""
    rows = []
    remaining = budget - 2
    for skill in skills:
        row = skill.model_dump(include=fields)
        cost = len(json.dumps(row, ensure_ascii=False).encode()) + (2 if rows else 0)
        if cost <= remaining:
            remaining -= cost
            rows.append(row)
    return rows


def _top(scores, count):
    """Partial selection with deterministic ID order at the cutoff."""
    import numpy as np
    count = min(count, len(scores))
    floor = np.partition(scores, len(scores) - count)[-count]
    above = np.flatnonzero(scores > floor)
    tied = np.flatnonzero(scores == floor)[:count - len(above)]
    return np.concatenate((above[np.argsort(-scores[above], kind="stable")], tied))


def _diverse(matrix, scores, k):
    """Cut at a clear relevance gap, then penalize redundant search hits."""
    import numpy as np
    pool = _top(scores, 2 * k)
    for i in range(3, len(pool)):
        if scores[pool[i-1]] - scores[pool[i]] >= 0.18:
            pool = pool[:i]
            break
    vectors = matrix[pool]
    relevance = scores[pool]
    redundancy = np.zeros(len(pool))
    chosen = []
    for _ in range(min(k, len(pool))):
        best = np.argmax(0.8 * relevance - 0.2 * redundancy)
        chosen.append(pool[best])
        relevance[best] = -np.inf
        redundancy = np.maximum(redundancy, vectors @ vectors[best])
    return chosen


@lru_cache(maxsize=1)
def _encoder():
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(MODEL / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=128)
    tokenizer.enable_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(str(MODEL / "model.onnx"), options,
                                   providers=["CPUExecutionProvider"])

    def encode(texts):
        tokens = tokenizer.encode_batch(texts)
        mask = np.array([t.attention_mask for t in tokens], dtype=np.int64)
        hidden = session.run(None, dict(input_ids=np.array([t.ids for t in tokens], dtype=np.int64),
                                        attention_mask=mask, token_type_ids=np.zeros_like(mask)))[0]
        return (hidden * mask[:, :, None]).sum(axis=1).astype("float32") / mask.sum(
            axis=1, keepdims=True).astype("float32")
    return encode


def _read(path):
    return Skill.model_validate_json(path.read_bytes())


class _Library:
    def __init__(self, directory, semantic):
        self.directory = directory
        self.stamps = {}
        self.texts = {}
        self.semantic = semantic
        self.vectors = {}

    def sync(self, files):
        changed = {key for key, stamp in files.items() if self.stamps.get(key) != stamp}
        removed = self.stamps.keys() - files.keys()
        if not changed and not removed:
            return
        updates = {}
        for key in sorted(changed):
            skill = _read(self.directory / f"skill-{key:04}.json")
            updates[key] = f"{skill.name} {skill.description}"
        if self.semantic:
            import numpy as np
            self.vectors.update(self._embed(updates))
            for key in removed:
                self.vectors.pop(key)
            self.keys = sorted(self.vectors)
            self.matrix = np.stack([self.vectors[key] for key in self.keys])
            self.matrix /= np.maximum(np.linalg.norm(self.matrix, axis=1, keepdims=True), 1e-9)
        for key in removed:
            del self.texts[key]
        self.texts.update(updates)
        self.stamps = files

    def _embed(self, updates):
        import numpy as np
        from contextlib import closing

        vectors = {}
        with closing(sqlite3.connect(self.directory / ".minilm-v1.sqlite3")) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS embeddings (text TEXT PRIMARY KEY, vec BLOB)")
            missing = []
            for text in dict.fromkeys(updates.values()):
                row = db.execute("SELECT vec FROM embeddings WHERE text=?", (text,)).fetchone()
                if row:
                    vectors[text] = np.frombuffer(row[0], dtype="float32")
                else:
                    missing.append(text)
            for i in range(0, len(missing), 32):
                batch = missing[i:i+32]
                for text, vec in zip(batch, _encoder()(batch)):
                    vectors[text] = vec
                    db.execute("INSERT OR IGNORE INTO embeddings VALUES (?,?)", (text, vec.tobytes()))
        return {key: vectors[text] for key, text in updates.items()}

    def rank(self, query, k, diversify):
        if self.semantic:
            import numpy as np
            vector = _encoder()([query])[0]
            vector = vector / max(np.linalg.norm(vector), 1e-9)
            scores = np.einsum("ij,j->i", self.matrix, vector)
            ranked = _diverse(self.matrix, scores, k) if diversify else _top(scores, k)
            return [self.keys[i] for i in ranked]
        # Offline fallback for installations without the optional model.
        def grams(text):
            text = text.casefold()
            return set(zip(text, text[1:])) | set(text.split())
        terms = grams(query)
        return sorted(self.texts, key=lambda i: (-len(terms & grams(self.texts[i])), i))[:k]


@lru_cache(maxsize=1)
def _library(directory, semantic):
    if not semantic:
        warnings.warn("Skill model missing, using lexical Top-K. See skill_tools/README.md.")
    return _Library(directory, semantic)


def candidates(query: str, k: int, *, diversify=False) -> list[Skill]:
    directory = store.SKILLS_DIR
    if not directory.is_dir():
        return []
    with _lock:
        files = {}
        with os.scandir(directory) as entries:
            for entry in entries:
                match = store._FILENAME.fullmatch(entry.name)
                if match:
                    stat = entry.stat()
                    files[int(match[1])] = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        if len(files) > k:
            library = _library(directory, (MODEL / "model.onnx").exists())
            library.sync(files)
            keys = library.rank(query, k, diversify)
        else:
            keys = sorted(files)
        return [_read(directory / f"skill-{key:04}.json") for key in keys]
