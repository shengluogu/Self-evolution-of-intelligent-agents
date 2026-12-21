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

## ALFWorld 纠错实验

### 从一败一胜自动提炼规则

选择同一实例、同一数据划分、均检索到目标技能的两份运行日志。下面的命令调用一次模型，提炼至多一条条件规则。输出目录使用独立实验库，文件名沿用原技能 ID。已有同名文件时停止，避免覆盖旧版本。

```bash
python -m skill_tools.learn_rule skills/skill-0001.json failure.json success.json logs/candidate
python main.py --mode alfworld --memory --skills-dir logs/candidate --search-hook a_module:search_skill
```

模型只看到任务、技能正文和双方有效步骤的动作与反馈。程序核对两边的引用步号，排除模型或环境异常，保留原步骤，将新条件写入 `recovery_rules`，把正负例写入 `evidence`。步号有效不能保证模型归因正确，需换实例复测。输出只含指定技能，多技能实验需另外复制其他条目。

`--memory` 从本局完整反馈恢复已到达但未查看的位置、已查看的位置及物品、当前持有物。进入关闭的容器所在位置只算到达，看到内容才算查看。正常拿取和放下会更新记录。每轮直接从轨迹重建，不额外调用模型。

### 四组配对试跑

用鸡蛋加热后放入冰箱的同一实例提炼规则。失败轨迹反复开关微波炉，成功轨迹由手写温度检查辅助完成。模型引用失败第 13–16、18 步和成功第 9–13 步，提炼出“物品在微波炉附近且可操作时，应显式执行加热，放入和开关门不能代替加热”。

以下三题与提炼实例分离。使用 deepseek-flash，关闭思考，valid_seen，每格一次，最多 30 步。四组均冻结同一条已有导航纠错条件的加热技能，规则组额外加载自动提炼的条件。评测期间关闭手写温度检查和动态补查。表格为完成步数。

| 任务实例 | 原技能 | 仅记忆 | 仅新规则 | 记忆与新规则 |
| --- | ---: | ---: | ---: | ---: |
| Potato-None-Fridge-12 | 超时 | 29 | 9 | 9 |
| Tomato-None-DiningTable-16 | 15 | 22 | 12 | 20 |
| Apple-None-Microwave-19（冷却） | 超时 | 超时 | 超时 | 超时 |

冷却苹果时四组均检索到加热技能，存在任务不匹配。原技能组查看了 5 个地点，组合组查看了 10 个，均未完成。单次试跑有随机性，无法据此判断整体成功率提升。

### 手写温度检查与局部纠错

可独立开启 `--goal-check`，也可与 `--recovery` 组合。它针对 ALFWorld 中明确要求加热或冷却再放置的英文任务。例如，冰箱可以是热鸡蛋的最终位置，抵达冰箱并不代表需要冷却鸡蛋。

检查器按物品编号查找最近一次经环境反馈确认的温度变化。若模型过早放下目标物或选择了相反的温度操作，检查器优先从当前合法动作中选择目标操作，其次尝试前往对应设备。完成后允许放置。无法确认目标或找不到合法替代动作时沿用原提议。触发时 `trace[].goal_check` 保存原提议、原因和替代动作，`trace[].action` 记录实际执行动作。

这是手写的执行规则，独立评估它时应冻结两组技能库并保持检索设置一致。它不解决物品搜索问题。

在已有 ALFWorld 环境中配置 DEEPSEEK_API_KEY 后运行。实验库与原有技能分开。

```bash
python main.py --mode alfworld --recovery --episodes 2 --max-steps 30 \
  --search-hook a_module:search_skill --extract-hook a_module:extract_skill \
  --save-hook a_module:save_skill --skills-dir logs/recovery/skills --log-dir logs/recovery
```

连续两次动作被拒或收到 `Nothing happens.` 时，系统用任务、最近指令、反馈与观察补查一次技能。每局最多补查一次，空结果或异常时沿用原技能。日志中的 `retry_search` 记录触发步号、查询和原技能 ID。

任务结束后，`recovery_events` 记录两种相邻纠错。第一种是前往某处的命令被拒，但当时已可直接对同一目标操作，下一步实际执行成功。第二种是取放被拒，打开同一容器后，原命令变为合法并执行成功。规则只使用可见的合法动作和反馈。失败任务保留局部证据供复查，只有成功任务进入提取和保存流程。

提取时保留原步号，折叠反馈和合法动作都相同的连续重复观察。模型对照已有技能步骤提出条件修正，沿用原有查重合并接口。可在 `candidate_skill.evidence` 中查找 `recovery` 并对照 `trace`，用 `save_result` 查看新增或合并结果。命中规则只表明发生局部恢复，技能收益仍需在独立任务上验证。

当模型引用了完整的纠错证据时，程序将对应的条件写入 `recovery_rules`。若候选匹配已有技能，保留原步骤，只给最匹配的一条追加去重后的条件和证据。后续检索会将条件提供给决策模型，原始证据只用于追溯。冻结技能库做评测时，即使关闭提取，已存条件也会生效。

离线运行 `python -m unittest test_recovery -v`。做对照时去掉 `--recovery`，使用相同初始内容的另一份实验库，核对两组任务 ID 和步数预算。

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
