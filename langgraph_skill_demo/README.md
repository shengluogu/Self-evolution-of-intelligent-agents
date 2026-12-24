# Agent Loop：ALFWorld 与 MiniWoB++

[WSY 工作记录](WSY_PROGRESS.md) 汇总 ALFWorld 技能提取、纠错、经验积累和目标搜索的分工、实验结果、问题处理与遗留限制。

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

ALFWorld 建议使用 Linux 或 WSL，以下命令使用 Python 3.11。

```bash
git clone https://github.com/shengluogu/Self-evolution-of-intelligent-agents.git
cd Self-evolution-of-intelligent-agents/langgraph_skill_demo
conda create -y -n langgraph-alfworld python=3.11
conda activate langgraph-alfworld
python -m pip install -r requirements.txt alfworld
alfworld-download
```

数据默认下载到每个人的 `~/.cache/alfworld`，运行时自动从该目录读取。

运行完整向量检索前，在当前模块目录按[本地技能索引](skill_tools/README.md#本地技能索引)下载模型和分词器。运行 `python bench_skills.py` 可离线检查召回，基准用模拟模型复核，实际语义筛选仍需要 API Key。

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

### 目标拿取与搜索

启用 ALFWorld 记忆时，决策器从任务文本提取目标类别。空手时优先提示可直接拿取的目标和已知位置，未知时提示先检查可能的开放表面，再查看未检查的容器。模型可选动作中过滤其他类别的拿取命令。双物品任务还排除已确认放到指定目的地的实例。无法识别、已持有物品或未开启记忆时保留原行为。环境动作表和合法性校验不变。

[固定技能的策略对照实验](experiments/search_check/README.md)

### 从可回放的状态变化提取技能

`--evolve` 在没有同实例纠错候选时使用以下流程。普通多技能钩子也识别状态变化，环境回放需要自动进化模式提供场景信息。

1. 复用 ALFWorld 的反馈解析，记录持有物、位置、已检查地点、新开启容器、物品位置及加热等操作变化。保留原始步号，证据中的 `changes` 可与反馈核对。
2. 在同一场景先回放原轨迹，再尝试跳过抵达目标前的搜索片段、重复动作和检查动作。最多尝试六次。每次连同此前已删的动作一起重放，只有仍能完成任务才接受本次删除。提取时以原始有效轨迹为证据，附上成功回放保留和省略的步号及变化的反馈。某次搜索可省只说明该场景下存在更短路径。
3. 在名称、描述和步骤之外，提取 `preconditions`（何时可用）、`effects`（预期变化）和 `success_criteria`（如何从反馈确认）。例如，拿取目标物的起点是能看到并接近目标，预期变化是持有它，确认信号是环境报告拿取成功。旧技能仍可使用。

提取器要求模型说明经验价值（`insight`），缺少说明时跳过候选。优先保留工具使用条件、探索策略和跨步骤的计数逻辑。说明只用于提取，技能接口保持不变。非空说明无法保证经验有用，仍需评分和迁移验证。

[初版提取对照](experiments/structured_extraction/README.md) · [策略提取对照](experiments/strategy_extraction/README.md)

### 多次执行如何积累经验

运行 ALFWorld `--evolve` 时，复用同一个 `--skills-dir` 即可跨轮积累。普通运行、验证分支不写入经验。沿用原有索引、语义查重、评分和发布流程。参考 [ExpeL](https://github.com/LeapLabTHU/ExpeL) 的跨任务归纳，以及 [Skill Creator](https://github.com/anthropics/skills/tree/main/skills/skill-creator) 的同题基线比较。

- 在技能目录下的 `experience/` 按数据划分和任务类型分别记录操作摘要。即使没有新技能发布，也保留有效经历。相同摘要不重复写入，同一场景多次成功对同一操作条件只计一次。模型和环境异常不作为经验。
- 对比持有状态、位置和容器状态相近的操作。显式反馈确认或拒绝操作时才计数，同时出现两类反馈标记为待核查。超时不能否定一条规则。统计只反映局部操作，不能代替技能贡献评分。
- 提取时排除当前实例，最多提供十组操作统计、六种成功动作序列、两条成功及两条失败摘要。日志中的 `experience.json` 可核对实际输入。合并相同文字的规则时，在主证据旁用 `supporting_steps` 保留独立场景引用，不增加执行上下文。
- 反事实回放还会检查放下物品后再次取回的片段。若整段省去仍成功，不接受直接引用这些被省略的搬运动作的候选。历史实例不参加该轮发布验证，评测时使用独立技能目录，避免跨实验污染。

[历史经验、反例与迁移实验](experiments/experience/README.md)

### 在主线自进化流程中使用正负轨迹

`--evolve` 自动记录已检索技能的失败任务。在同一技能库中重试同一实例并成功时，若两次恰好有一条共同技能且内容仍与库中一致，系统优先尝试修正它。运行 `python main.py --mode alfworld --evolve --trial-id <实例编号>` 可指定要重试的实例。失败样本按数据划分和实例编号保存在技能库的 `failures/` 下，每个实例保留最近一次可用失败。

提炼时要求推荐动作和前置条件按顺序出现在成功证据中，失败轨迹只提供反例。得到修正时可查看日志目录中的 `revision.json`。无匹配或无新规则时沿用主线多技能提取。条件随候选进入贡献评分、旧版对照、晋升和检索，原始证据不进入决策提示。未通过旧版对照的候选不会覆盖正式技能。

### 整合后配对实验

复用鸡蛋任务的一败一胜，成功样本曾使用手写温度检查。另选三个 valid_seen 实例，在相同的主线记忆、反思和 24 步历史窗口下固定注入各组技能，关闭手写检查。使用 deepseek-flash，关闭思考，每格一次，30 步上限。表中为步数 / Token，超时均执行了 30 步。

| 任务 | 无技能 | 旧技能 | 修正技能 |
| --- | ---: | ---: | ---: |
| Potato-None-Fridge-12 | 12 / 14682 | 9 / 11654 | 9 / 12081 |
| Tomato-None-DiningTable-16 | 超时 / 61249 | 17 / 28018 | 8 / 12289 |
| Mug-None-Cabinet-3 | 超时 / 46432 | 超时 / 59433 | 10 / 11265 |

首版候选误把失败中的关门操作当作加热前提，三题分别为 27、18 步和超时。查看首轮结果后收紧了提炼提示，再跑修正组并复用两组对照，共 12 次环境执行。第二版相对无技能三胜，贡献分 0.738。相对旧版两胜一平，后验概率 0.875，低于 0.90，正式库保留旧版。两轮使用相同场景，这些数据仅用于开发验证。

### 离线提炼单条规则

选择同一实例、同一数据划分、均检索到目标技能的两份运行日志。下面的命令调用一次模型，提炼至多一条条件规则。输出目录使用独立实验库，文件名沿用原技能 ID。已有同名文件时停止，避免覆盖旧版本。

```bash
python -m skill_tools.learn_rule skills/skill-0001.json failure.json success.json logs/candidate
python main.py --mode alfworld --memory --skills-dir logs/candidate --search-hook a_module:search_skill
```

模型只看到任务、技能正文和双方有效步骤的动作与反馈。程序核对两边的引用步号，排除模型或环境异常，保留原步骤，将新条件写入 `recovery_rules`，把正负例写入 `evidence`。步号有效不能保证模型归因正确，需换实例复测。输出只含指定技能，多技能实验需另外复制其他条目。

ALFWorld 默认使用主线的局内记忆，记录已访问和未访问地点、检查情况、容器开关、持有物及物品最近操作。`--memory` 兼容旧命令，关闭记忆使用 `--no-alf-memory`。

### 整合前的四组配对试跑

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

## ALFWorld 日常自进化（WSL / Linux）

在本目录配置 DeepSeek 与 ALFWorld 后运行。普通命令仍使用原钩子，开启自动进化时不需要另配钩子。

```bash
python main.py --mode alfworld --evolve --episodes 1  # 真实执行与自动验证，会产生额外模型费用
```

- 每个任务开始时检索一次。索引召回与语义复核后，以验证贡献为主，结合日常使用的平滑成功率微调排序，最多注入两项。只把 ID、名称、适用描述和规则交给动作模型。日常共用记录不改写单技能的 Shapley 贡献。默认独立库为 `data/evolving-skills`，用 `--skills-dir` 切换，单库串行写入。
- 成功后优先匹配同实例的正负轨迹。常规提取结合原始有效轨迹、回放差异、相关技能、上次验证中表现最差的例子和失败反思。失败时记录反思及可配对的轨迹。
- 常规提取的每条规则须引用有效步骤。静态评分至少 0.60 才参加查重。优先保留一项有物品状态变化证据的候选，其余按分数排序，共保留最多两项。合并步骤必须能逐条追溯，冲突时不覆盖多条正式技能。只改描述也要验证目标和异类任务的召回变化。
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
