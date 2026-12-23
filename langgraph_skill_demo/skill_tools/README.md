# skill_tools：Skill 库与工具注册

三个工具（search / extract / save）+ 一个文件夹式 Skill 库。`a_module.py` 是 hook 入口，供 `main.py` 以 `module:function` 形式挂载。

## 用法

```bash
conda activate langgraph-alfworld
cd langgraph_skill_demo
export DEEPSEEK_API_KEY='你的 Key'  # 或写入本目录 .env（已 gitignore，勿提交）

# 单测（fake LLM，离线）
python -m unittest discover -v

# mock 模式（禁 save）：验证检索接入
python main.py --mode mock --episodes 2 --search-hook a_module:search_skill

# 真实 ALFWorld 全链路
python main.py --mode alfworld --split valid_seen --episodes 2 --max-steps 30 \
  --search-hook a_module:search_skill \
  --extract-hook a_module:extract_skill \
  --save-hook a_module:save_skill
```

## 工具一览

| 工具 | 文件 | 状态 | 行为 |
| --- | --- | --- | --- |
| `search_skill` | `search_tool.py` | ✅ | LLM 从最多 10 条候选摘要中挑相关 skill；库空返回 `[]` 不调 LLM |
| `extract_skill` | `extract_tool.py` | 已接入 | 对照已有摘要与成功轨迹，返回有逐步证据的新候选，已有经验完全覆盖时跳过 |
| `save_skill` | `save_tool.py` | ✅ | 一次 LLM 调用查重并产出最终 skill；无重复新建（新 id），有重复合并进第一条（保留其 id、删多余文件） |

## 本地技能索引

在 `langgraph_skill_demo` 目录下安装依赖并准备量化多语言 MiniLM。权重与缓存不进入 Git。

```bash
python -m pip install -r requirements.txt
mkdir -p data/skill-model
base=https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/resolve/main
curl -fL "$base/tokenizer.json" -o data/skill-model/tokenizer.json
curl -fL "$base/onnx/model_quantized.onnx" -o data/skill-model/model.onnx
python bench_skills.py
```

库超过候选上限后，按 name 和 description 编码（最多 128 个模型 token），用精确余弦相似度排序。search 从前 20 条中按分差和 MMR 选最多 10 条。extract 用任务召回最多 10 条摘要。save 保留最相似的 5 条含步骤记录供 LLM 查重。

仅限制请求中 skills 数组的 UTF-8 JSON 字节数，search 和 extract 各 1500 字节，save 3000 字节。超出剩余预算的记录整条跳过。若查重候选全部超限，save 抛出 ValueError 并停止写入。任务、轨迹、新候选和 search 返回的完整技能不受该预算限制。

每次查询检查 JSON 文件状态，仅对变化的记录重新读取。向量缓存在技能目录的 `.minilm-v1.sqlite3`，清理历史文本或切换模型时请停进程并删除该缓存。没有权重时会发出警告，退回词和相邻字符匹配，跨语言召回可能下降。

`bench_skills.py` 用临时库和模拟 LLM 测量请求构造耗时、JSON 字符数和目标进入候选集的比例。每组含 8 个不同目标，其余为相似表单任务。search 首次调用负责建库，save 复用该索引。结果不含网络、LLM 推理或落盘耗时。

## Skill 格式

`skills/` 一文件一 skill（`skill-0001.json`），纯 JSON、扁平、不绑定具体环境：

```json
{
  "id": "skill-0001",
  "name": "put-item-in-basket",
  "description": "什么任务适用、核心策略。",
  "steps": ["第一步", "第二步"]
}
```

必填 `id/name/description/steps`（str/str/str/list[str]），允许额外字段（校验不拒绝未知键）。

## 加新工具的标准流程

1. 在 `skill_tools/` 新建 `xxx_tool.py`
2. 在 `schemas.py` 补输入/输出模型
3. 用 `@tool` 注册四件套：

```python
from skill_tools.registry import tool

@tool(name="xxx", description="一句话用处", input=XxxInput, output=XxxOutput)
def xxx(...): ...
```

4. 需要 LLM 时 `from llm import deepseek_json`（JSON mode + Pydantic 校验，`DEEPSEEK_API_KEY`/`DEEPSEEK_MODEL` 环境变量，`.env` 自动加载；`max_tokens=256`，提示词要求简洁）
5. 需要存取库时 `from skill_tools import store`（`load_all/save/delete/next_id`）
6. 补离线单测：`patch("skill_tools.xxx_tool.deepseek_json", ...)` 注入 fake LLM

## 模块职责

| 模块 | 职责 |
| --- | --- |
| `../llm.py` | DeepSeek JSON 调用 + `.env` 读取（从 main.py 拆出，与主流程共用） |
| `schemas.py` | Skill / SkillCandidate / 各工具 I/O 模型 |
| `registry.py` | `@tool` 装饰器，登记到 `TOOLS` |
| `store.py` | `skills/` 读写、id 分配（`skill-%04d.json`，同 id 覆盖） |
| `test_*.py` | fake LLM 单测，不需要真实 Key |

## 注意

- 框架契约：search 抛异常任务照跑（记 `skill_errors`）；extract/save 抛异常记 `hook_error`，不翻案任务结果
- `--mode mock` 禁止挂 `--save-hook`（main.py 现有约束）
