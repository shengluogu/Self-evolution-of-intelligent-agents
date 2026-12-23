# Agent Loop：ALFWorld 与 MiniWoB++

Agent、环境与 Skill 已拆分；架构与扩展方式见 [架构说明](ARCHITECTURE.md)。现有 ALFWorld CLI 和三个 hook 签名保持兼容。

## 对接接口

现有 `a_module.py` 提供以下三个入口，也可用 `module:function` 注入其他实现：

| 负责人 | 启动参数 | 函数签名 |
| --- | --- | --- |
| A 检索 | `--search-hook a_module:search_skill` | `search_skill(task: str) -> list[dict]` |
| B 提取 | `--extract-hook a_module:extract_skill` | `extract_skill(task: str, trace: list[dict]) -> dict \| None` |
| A 保存 | `--save-hook a_module:save_skill` | `save_skill(candidate: dict) -> Any` |

调用顺序：A 检索 → C 执行任务 → 成功时 B 提取 → A 保存。B 的 `trace` 每步包含 `step`、`observation`、`allowed_actions`、`action`、`feedback`、`valid`；执行过的动作还包含 `reward`。

## 安装

```bash
git clone https://github.com/shengluogu/Self-evolution-of-intelligent-agents.git
cd Self-evolution-of-intelligent-agents/langgraph_skill_demo
conda create -y -n langgraph-alfworld python=3.11
conda activate langgraph-alfworld
python -m pip install -r requirements.txt alfworld
alfworld-download
```

数据默认下载到每个人的 `~/.cache/alfworld`，运行时自动从该目录读取。

## 运行

```bash
# 检查 Agent Loop 和 A/B 接口的单元测试
python -m unittest discover -q

# 输出 LangGraph 的 Mermaid 流程图
python main.py --graph

# 不调用模型，用两轮模拟任务检查执行流程
python main.py --mode mock --episodes 2

# 设置真实运行所需的 DeepSeek API Key
export DEEPSEEK_API_KEY='你的 Key'

# 在 valid_seen 运行两项任务，每项最多 30 步；三个 hook 依次接入 A 检索、B 提取、A 保存
python main.py --mode alfworld --split valid_seen --episodes 2 --max-steps 30 \
  --search-hook a_module:search_skill \
  --extract-hook a_module:extract_skill \
  --save-hook a_module:save_skill
```

流程图及详细状态见 [C任务流程图与运行说明.md](C任务流程图与运行说明.md)。

## 环境工具与 MiniWoB++

ALFWorld 已将交互分离为实例级 execute 工具；MiniWoB++ 按环境绑定 click、type_text、press_key。安装、配置、运行及计时说明见 [MiniWoB 接入说明](MINIWOB.md)。

## 在 WSL 中运行 MiniWoB++

以下命令在 WSL Ubuntu 终端执行。本机已安装 Python 环境、Chrome 和匹配驱动，可直接准备环境：

```bash
cd /home/nixnehc/Self-evolution-of-intelligent-agents
git switch chenx
git pull --ff-only
conda activate langgraph-alfworld
cd langgraph_skill_demo

export PATH="$HOME/.local/bin:$PATH"
export SE_BROWSER_PATH="$HOME/.cache/miniwob-browser/chrome-linux64/chrome"
export SE_DRIVER_VERSION=157.0.8103.78
export SE_OFFLINE=true
export SE_AVOID_STATS=true
```

浏览器路径和版本为本机安装配置；其他机器需先安装 `requirements.txt`、`requirements-miniwob.txt`、Chrome/Chromium 及匹配驱动，详见 [安装说明](MINIWOB.md#安装)。MiniWoB 不需要下载 ALFWorld 数据。`SE_OFFLINE` 仅控制 Selenium Manager 的版本查询，模型调用仍需要联网。

DeepSeek 密钥从本目录 `.env` 或环境变量 `DEEPSEEK_API_KEY` 读取。请勿提交 `.env`。

### 先运行一个任务

不挂 Skill hooks，先观察 Agent 是否能完成登录：

```bash
python main.py \
  --mode miniwob \
  --task login-user \
  --seed 0 \
  --episodes 1 \
  --max-steps 20
```

结束时终端输出 `status`、`steps`、`skill_status` 和 JSON 日志路径 `log`。`status=success` 表示任务成功；未挂提取 hook 时，`skill_status=pending_extract_hook` 是正常结果。默认日志位于本目录 `logs/`，可打开输出中的 JSON 文件查看每步观察、工具动作与反馈。

### 运行 Skill 闭环

```bash
python main.py \
  --mode miniwob \
  --task login-user \
  --seed 0 \
  --episodes 2 \
  --max-steps 20 \
  --search-hook a_module:search_skill \
  --extract-hook a_module:extract_skill \
  --save-hook a_module:save_skill
```

两轮依次使用 seed 0、1。每轮先检索技能，任务成功后再尝试提取和保存；是否产生新技能由提取结果决定，`no_candidate` 不表示任务失败。日志中的 `retrieved_skill_ids` 可用于检查后续任务是否检索命中，但不能单凭命中判断技能提高了成功率。

MiniWoB 默认技能目录为 `data/miniwob-skills/`，与 ALFWorld 分开；可用 `--skills-dir` 指定其他目录。若想从空库开始，可指定一个尚未使用的目录，例如 `--skills-dir logs/miniwob-demo-skills`。

可将任务替换为 `click-test-2`、`click-button`、`enter-text` 或 `click-checkboxes`。任务名不带 `miniwob/` 前缀和 `-v1` 后缀。

### 浏览器显示与时限

当前 Adapter 使用 `render_mode=None`，即无头模式：真实网页会被操作，但不会弹出浏览器窗口。当前没有可视化启动参数；终端和 JSON 日志可查看执行结果。可见浏览器需要后续增加 `render_mode="human"` 配置支持。

默认配置 `config/miniwob.yaml` 将任务墙钟时限设为 120 秒，包含模型推理时间；`--max-steps` 只控制 Agent 步数。这个时限扩展了原始 MiniWoB 设置，结果不应直接与原始限时基准比较。

## ALFWorld 日常自进化（WSL / Linux）

在本目录配置 DeepSeek 与 ALFWorld 后运行。普通命令仍使用原钩子，开启自动进化时不需要另配钩子。

```bash
python main.py --mode alfworld --evolve --episodes 1  # 真实执行与自动验证，会产生额外模型费用
```

- 每个任务开始时检索一次。索引召回与语义复核后，以验证贡献为主，结合日常使用的平滑成功率微调排序，最多注入两项。只把 ID、名称、适用描述和规则交给动作模型。日常共用记录不改写单技能的 Shapley 贡献。默认独立库为 `data/evolving-skills`，用 `--skills-dir` 切换，单库串行写入。
- 成功后结合有效轨迹、相关技能、上次验证中表现最差的例子和失败反思提炼。发现疑似绕路时，在环境中单步删除重放，最多检查三步，不调用模型。单步可删不代表可以一起删。失败只记反思。
- 每条规则须引用有效步骤。静态评分至少 0.60 才参加查重，按分数优先保留最多两项。合并步骤必须能逐条追溯，冲突时不覆盖多条正式技能。只改描述也要验证目标和异类任务的召回变化。
- 每次最多验证 3 个不同物品的场景，按场景逐轮验证全部子集。双技能最多 12 次环境执行，必要时另加最多 3 次旧组合对照。每次上限 80 步。三例预算下，达到 90% 后验门槛需要三连胜。所有组合都已出现非胜场时提前停止。
- 同场景全部成功时，按 Shapley 分摊步数与 Token 节省，各占一半。有失败时用成功贡献。每个成员平均贡献须为正，组合还须通过 `promotion.py` 的收益与无退化检查。替换操作规则需再战胜旧组合。以 `decision.json` 的 `published` 为实际写入结果，`nominated` 仅代表提名。
- DeepSeek 检索关闭思考，初始上限 512。其余使用低强度思考，动作 2,048、反思 4,096、提炼 3,200、静态评分 2,048。遇到 `finish_reason=length` 拒绝正文，翻倍补试一次。总用量包含失败和补试，贡献评分扣除失败请求消耗。
- 日常日志在 `logs/loop` 的独立目录，含原始请求和响应，请勿公开。可用 `--trial-id` 固定场景。未配置本地向量模型时沿用索引的词汇回退。

### 三类任务复测

在空的 `logs/closed_v2` 目录运行。旧版验证日志存在时会加载其摘要并排除对应场景。代码、模型、输入或技能发生变化后，请保留旧记录并换用空目录。验证会产生模型费用。

```bash
python validate_loop.py  # 加热、灯光检查、双物品，按日常门槛提前停止
python loop_report.py    # 离线核对注入内容、历史、记忆和用量，生成汇总
```

[本轮结果](experiments/closed_v2/README.md)中，候选库用于诊断，只有通过验证才会写入正式库。[历史固定预算结果](experiments/closed_loop/README.md)保留 3、5 例对照。需要复测固定预算时，单独调用 `validate_loop.fixed_comparison` 并指定新的目录，默认不运行。
