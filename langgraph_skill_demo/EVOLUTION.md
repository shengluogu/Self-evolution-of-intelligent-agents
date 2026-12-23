# SkillEvo 课程实验

在 langgraph_skill_demo 下使用已有 ALFWorld 环境。查看 logs/evolution_v1/index.html，选择场景、重放编号、候选版本，切换三组场景并同步播放。动画为真实命令序列回放，时间间隔不代表 API 耗时。

## 复现

需要 logs/quality_v4 的三条原技能、对应来源和原任务记录。prepare 和竞争会产生 DeepSeek 费用。各版本缓存有效试验，不能把不同参数或技能混入旧目录。需要重新独立复现时修改 evolution.ROOT 为新目录。不要公开 API 原始日志。

```bash
export OMP_NUM_THREADS=1
python evolution.py prepare      # 来源重放、模型诊断与第一代
python evolution.py select       # 三版本 × 两场景 × 三类
python evolution_feedback.py     # 第一轮无人晋升的类别再变异一次，冻结选择后复测反馈版
python evolution.py test         # 原版与首轮挑战者，读取首轮选拔结果
python evolution_report.py       # 离线核验与生成演示
python -m unittest discover
```

## 评价与限制

- 来源只取 valid_seen。保留相同动作序列做逐条删除实验，不把可单删动作合并为必然可删集合。真实执行候选时仍须由 DeepSeek 逐步选择动作。
- 选拔看正例命中、命中执行成功、迁移场景、成本与动作有效性，组合性缺失。只有单技能库，不估计负例误触发率。迁移场景完成也可能只是基座模型的能力，需结合命中列理解。
- 基准为原版。不能损失已成功任务，须两次命中。先比成功数，持平时至少降低 5% 等权相对成本。该阈值为工程选择。有效动作比例是诊断项，不能单独当作晋升依据。
- 第二轮读取选拔结果。如果低成本候选漏召回则拼接原描述与新步骤，否则让模型结合成本、重复轨迹提炼短规则并保留原描述。每类最多再试一个版本。
- 所有晋升仅限本实验，正式技能库未替换。复测任务已在以前实验出现过，本轮不用于选版。各组独立从初始状态开始，每例一次，不能声称稳定提升或统计显著。

## V2 不确定性感知晋升

在 langgraph-alfworld 环境、本目录执行。依赖原有 logs/evolution_v1 的四个候选、初筛及原任务 ID，日志保留在 logs/evolution_v2。使用原 DeepSeek 配置。

```bash
mkdir -p logs/evolution_v2
python -u evolution_v2.py >> logs/evolution_v2/run.log 2>&1  # 实际调用模型，跳过已完成的运行
python promotion_report.py  # 离线核对提示词与配对，生成页面和表格
python -m unittest discover  # 测试
```

旧规则在两例初筛上复算，挑战者只取全部命中、无成功转失败且排名最高的一名。对新的不同物品分两批验证（3+2），使用 promotion.evaluate 的 Beta 胜率后验与覆盖、退化、成本约束，详见输出 README。正式库不变。所有决定在复测前写入各类 decision.json，禁止覆盖不同结果。active.json 为隔离选版。调整规则或实验配置应另建目录，不混用缓存。页面可离线打开，保留相邻目录以查看日志。
