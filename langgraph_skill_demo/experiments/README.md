# ALFWorld 实验记录

- [多技能对照](multi_v1/README.md) 含 3 类任务共 15 次运行，每类目录中 source 为提炼来源，none、A、B、AB 为固定组，auto 为真实检索。各类技能 ID 独立。逐步日志仅保留观察、动作、反馈、有效性和奖励。原始 API 消息、运行环境和缓存未发布。
- [第一轮技能进化](evolution_v1/runs.csv) 33 次运行，含候选选拔和复测。
- [不确定性晋升](evolution_v2/runs.csv) 26 次新增验证和 6 次复测，复用第一轮初筛。两轮复测使用相同任务，不能合并为独立样本。

自动组 54 步，无技能 57 步，固定双技能 46 步。三个任务全部通过，单次运行存在随机性。评分见 [scores.json](multi_v1/scores.json)，成功贡献均为零。正数代表节省。自动组单独报告，不参与固定组归因。

在 langgraph_skill_demo 下运行 python experiments/check_scores.py 可离线复算。重新调用模型需要本地环境和旧实验输入，见 [MULTI.md](../MULTI.md) 和 [EVOLUTION.md](../EVOLUTION.md)。
