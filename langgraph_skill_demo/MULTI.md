# 一次提炼多个技能

在原命令中使用 --extract-hook multi_extract:extract_skills --save-hook a_module:save_skill --search-hook a_module:search_skill。默认单技能接口保持兼容。只在任务开头检索，在成功后提炼 0–4 个候选并逐项查重保存，部分失败见 save_results 和 skill_errors。

运行 python multi_run.py 后执行 python multi_report.py。实验以隔离库直接保存原候选，避免合并改写。复用 logs/quality_v4 的三条成功轨迹，固定组测前两项所有子集，auto 由模型选择。复跑跳过已完成记录，更换候选请使用独立目录。

skill_quality.score_group 接收以 frozenset(技能ID) 为键的同场景全部子集轨迹。update 可传 factorial=该映射取得 contribution。不把组合成功计入单项成功率。需要 2 的 n 次方组，缺组拒绝归因。按任务和版本隔离 ID。成功贡献以成功概率差为单位，效率只比较共同成功，正数表示节省。单例不足以判断稳定收益。
