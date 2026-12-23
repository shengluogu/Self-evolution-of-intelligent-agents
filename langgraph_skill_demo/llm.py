"""DeepSeek JSON 调用封装，供 main 与 skill_tools 共用。

从 main.py 拆出；.env 读取放在这里，import 时自动加载。
"""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
import json
import os
from pathlib import Path
from typing import Any

from openai import OpenAI
from pydantic import BaseModel


def _load_env() -> None:
    """读取同目录 .env（KEY=VALUE 逐行）；已存在的环境变量优先。"""
    env_path = Path(__file__).parent / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


_load_env()

MODEL_NAME = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")


_batch = ContextVar("batch_client", default=None)


@contextmanager
def batch_client():
    """Reuse HTTPS connections in evaluation jobs only."""
    import httpx

    with OpenAI(api_key=os.environ["DEEPSEEK_API_KEY"], base_url="https://api.deepseek.com",
                timeout=httpx.Timeout(60, connect=8), max_retries=3) as client:
        token = _batch.set(client)
        try:
            yield
        finally:
            _batch.reset(token)


def deepseek_json(system_prompt: str, payload: dict[str, Any], schema: type[BaseModel], *,
                  max_tokens: int = 256) -> BaseModel:
    """Keep the original DeepSeek JSON + Pydantic boundary for action selection."""
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise RuntimeError("请先设置 DEEPSEEK_API_KEY（环境变量或 skill_demo 目录下 .env）")
    import time

    budget = {"Rubric": 2048, "ActionChoice": 2048, "Reflection": 4096, "Parts": 3200,
              "ExtractOutput": 3200, "SearchOutput": 512}
    max_tokens = budget.get(schema.__name__, max_tokens)
    request = dict(model=MODEL_NAME, response_format={"type": "json_object"},
                   messages=[{"role": "system", "content": system_prompt},
                             {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
                   max_tokens=max_tokens)
    if schema.__name__ == "SearchOutput":
        request["extra_body"] = {"thinking": {"type": "disabled"}}
    else:
        request["reasoning_effort"] = "low"
    log = os.getenv("DEEPSEEK_LOG_PATH")
    with (nullcontext(_batch.get()) if _batch.get() else OpenAI(api_key=api_key, base_url="https://api.deepseek.com", timeout=60.0,
                max_retries=2)) as client:
        for attempt in range(2):
            start = time.monotonic()
            content = None
            response = None
            error = None
            truncated = False
            try:
                response = client.chat.completions.create(**request)
                content = response.choices[0].message.content if response.choices else None
                truncated = bool(response.choices and response.choices[0].finish_reason == "length")
                if truncated:
                    raise ValueError("DeepSeek output truncated (finish_reason=length)")
                if not content or not content.strip():
                    raise ValueError("DeepSeek 返回空 JSON 内容")
                return schema.model_validate_json(content)
            except ValueError as exc:
                error = str(exc)
                if response is None or attempt == 1:
                    raise
            except Exception as exc:
                error = str(exc)
                raise
            finally:
                if log:
                    record = dict(truncated=truncated, schema=schema.__name__, attempt=attempt + 1,
                                  seconds=time.monotonic() - start, request=request,
                                  response=response.model_dump(mode="json") if response else None,
                                  error=error)
                    path = Path(log)
                    try:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        with path.open("a", encoding="utf-8") as stream:
                            stream.write(json.dumps(record, ensure_ascii=False).replace(api_key, "[redacted]") + "\n")
                    except OSError as exc:
                        import logging
                        logging.warning("Cannot write DeepSeek log: %s", exc)
            if truncated or not content or not content.strip():
                request["max_tokens"] = min(8192, 2 * request["max_tokens"])
