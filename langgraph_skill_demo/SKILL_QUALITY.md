# ALFWorld 技能质量评估

在 langgraph_skill_demo 目录和已有 ALFWorld 环境下运行。默认 main.py、正式技能库与 MiniWoB 流程不变。
每类使用独立目录，跨目录标识按任务类别和技能文件 SHA-256 区分。
使用新的输出目录运行另一轮，单类已有 episode.json 会复用。中断留下的不完整目录不会自动覆盖。

```bash
# 真实请求会产生 DeepSeek 费用，已有结果仅复算时跳过前四行
umask 077
r=logs/quality_new
mkdir -p "$r"
for f in heat cool pick clean light two; do python evaluate_alfworld.py "$r" "$f" > "$r/$f.log" 2>&1; done
# 每个未评审的版本发起一次语义评审，并保存评语
python quality_report.py "$r" --review
# 离线重算，不调用 API
python quality_report.py logs/quality_v1
python -m unittest discover
```

可选实时模式：在 evaluate_alfworld.py 的类别参数后追加 --live，会在测试前评审、低于 60 分时跳过新测试，并在任务结束时更新该类 metrics.json。本轮使用事后评审，未按评分筛除样本。

## 实验约定

按官方可用游戏路径排序取每类首例 valid_seen 生成，在 valid_unseen 中排除首次生成物品后取首例。
只用任务描述、当前观察、允许动作和历史做决策。两个测试分支使用同一实例，测试关闭提取和写入。
清洗、冷却、加热及灯光在首次未入库时分别以 Cloth、Bowl、Mug、CD 补做生成。
前三类若仍未生成，quality_demo.py 仅在已见场景使用公开命令示范，模型提炼。示范不参与正式对照。
实验先收集后评审以保留低分样本。没有技能时跳过有技能组。提取失败或服务异常请检查日志。
本地日志含模型输入输出，默认不要公开。网络连接耗时可能有很大波动。

## 质量分与决策

- assess 检查成功轨迹中动作、反馈及来源编号。每一步须有按序的独立证据，仅适用于单一来源候选。
  证据完整占 30%，其余四项由评审模型按 0 至 4 打分，泛化 25%、简洁 20%、完整 15%、边界 10%。
  仅核对来源不能证明因果性，模型评审也可能有偏差。
- update 输入同一版本的历次独立复用。只计单技能命中，排除模型、环境和钩子异常。
  成功率用 (成功次数+1)/(次数+2)，占 40%。合法且无明确无效反馈的比例占 15%。
  如有独立 reference_steps，成功轨迹取 min(1,参考步数/步数) 占 20%。
  至少两个 transfer_group 后宏平均成功率占 15%，五条以上效率样本取 1-min(1,2×总体标准差) 占 10%。
  缺项重新归一化。测试用无技能组只用于消融，不充当专家参考。
- 原分为 (5×静态+n×在线)/(5+n)。修订分为 (静态+n×修订在线)/(1+n)，没有有效记录时不出修订分。
  修订在线对观察、命令、反馈和合法动作都相同的重复转移每次扣半步，避免完全等同于非法动作。
  重访可能合理，需结合 potential_loops 标出的步号检查。系数为本轮启发式选择，尚未独立验证。
- compare 比较成对运行，步数只比较共同成功实例。Token 与耗时按整个测试阶段计入检索和重试。
  verdict 对目标退化或非目标负迁移建议复核，少于五对或缺少非目标验证时不自动推荐晋级。
  低于 60 分建议重提炼，低于 80 分建议复核（均看静态分）。只给建议，不自动替换或删除生产技能。
- 报告按每类一对生成。扩展时可用 update 汇总多个实例、compare 比较新旧技能、verdict 传入多对及负对照。
  命中只能证明注入，不能直接证明采纳。只在一个候选的独立库上检索不能验证大库误召回率。

复核提示：名称、描述和步骤中若至少两处出现原物品的英文词，object_warning 会提示可能限制迁移。
这个词匹配只作人工复核提示，不能证明技能无法泛化。两组的初始观察和任务 ID 必须相同。

## 80 步失败复测

ALFWorld 默认 80 步，同时受 config/alfworld_text.yaml 和智能体步数上限约束，取较小值。CLI 仅在 alfworld 模式启用反思。直接调用 build_graph 时传入 max_steps=80、reflector=policies.reflection.reflect，并给足图递归预算。MiniWoB 与 mock 默认行为保留。

- 同一动作连续三次且没有进展，下一次决策注入提示。
- 每次决策前，取最近十步，若至少六次转移在本局更早处出现过，则调用 DeepSeek 反思。转移按观察、命令、反馈和可选动作集合识别。两次至少间隔十步，最多两次。反思建议作为参考保留到本局结束。
- 环境任务失败后反思一次，记录原因、建议、证据步号。模型或环境接口异常不学习。反思异常单独记录。终局建议不会自动写入技能库，也不跨组注入。
- 在项目目录执行 python replay_failures.py 读取 logs/quality_v1 下失败记录，按原 trial_id 复测，写入 logs/quality_v2。已成功落盘的复测不会覆盖。只在技术错误时重试，保留每次尝试。
- python compare_failures.py 离线校验任务、初始观察、技能上下文与反思注入，更新 README 和 CSV。汇总统计采用最终有效尝试，额外尝试单独保留。

## 历史窗口和结构化记忆

ALFWorld 默认保留最近 24 步及局内记忆。main.py 可指定 --alf-history 24 --no-alf-memory 只启用窗口，或 --alf-history 12 --no-alf-memory 复现旧配置。MiniWoB 仍保留 12 步且不使用此记忆。

policies/alfworld_memory.py 从本局已发生的公开动作反馈重建当前地点、持有物、已访问位置、可见内容、未检查的关闭容器、未访问位置、物品最后已知位置和最近操作。记忆属于本局，不会跨任务或写入技能库。依赖英文反馈模板，缺失记录并不证明物体不存在。记忆不额外调用模型，但会增加每步输入。反思仍按原逻辑使用历史。

从 langgraph_skill_demo 运行以下命令。复测读取 quality_v1 的失败清单，复用 quality_v2 的 80 步基线，已完成的样本自动跳过。未来再次独立试验要另选空输出目录。

```bash
# 两阶段顺序运行，调用 DeepSeek
ALF_REPLAY=history24 OMP_NUM_THREADS=1 python replay_failures.py
ALF_REPLAY=memory24 OMP_NUM_THREADS=1 python replay_failures.py
# 离线复算，含逐请求历史和记忆核验
python compare_memory.py
```
