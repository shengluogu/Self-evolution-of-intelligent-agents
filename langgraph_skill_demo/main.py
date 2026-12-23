"""CLI assembly. Environment, agent and skill components are independent."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
from core.runner import State, build_graph, save_run
from environments.factory import create_environment
from policies.llm_policy import ActionChoice, choose_action_with_deepseek, choose_first_legal_action
from skill_hooks import SkillHooks

def main() -> None:
    parser = argparse.ArgumentParser(description="ALFWorld 文本环境 Agent Loop")
    parser.add_argument("--graph", action="store_true", help="输出 LangGraph Mermaid 流程图")
    parser.add_argument("--mode", choices=["mock", "alfworld", "miniwob"], default="mock")
    parser.add_argument("--episodes", type=int, default=1)
    parser.add_argument("--max-steps", type=int)
    parser.add_argument("--recovery", action="store_true", help="ALFWorld 纠错提取与受阻重检索")
    parser.add_argument("--goal-check", action="store_true", help="检查 ALFWorld 取放任务的加热或冷却前置条件")
    parser.add_argument("--memory", action="store_true", help="兼容旧命令，ALFWorld 默认启用记忆")
    parser.add_argument("--alfworld-data", default=os.getenv("ALFWORLD_DATA", str(Path.home() / ".cache" / "alfworld")))
    parser.add_argument("--alfworld-config", default=str(Path(__file__).parent / "config" / "alfworld_text.yaml"))
    parser.add_argument("--split", choices=["valid_seen", "valid_unseen"], default="valid_seen")
    parser.add_argument("--search-hook", help="同学 A 的 module:search_skill")
    parser.add_argument("--extract-hook", help="同学 B 的 module:extract_skill")
    parser.add_argument("--save-hook", help="同学 A 的 module:save_skill")
    parser.add_argument("--log-dir", type=Path, default=Path(__file__).parent / "logs")
    parser.add_argument("--skills-dir", type=Path, help="Independent skill library directory")
    parser.add_argument("--task", default="click-test-2", help="MiniWoB task name")
    parser.add_argument("--seed", type=int, default=0, help="MiniWoB initial seed, incremented per episode")
    parser.add_argument("--miniwob-config", type=Path, default=Path(__file__).parent / "config" / "miniwob.yaml")
    parser.add_argument("--alf-history", type=int, default=24, help="ALFWorld 近期动作窗口")
    parser.add_argument("--no-alf-memory", action="store_true", help="关闭 ALFWorld 局内结构化记忆")
    parser.add_argument("--evolve", action="store_true", help="ALFWorld 自动验证和晋升")
    parser.add_argument("--trial-id", help="指定自动进化的 ALFWorld 场景")
    args = parser.parse_args()
    if (args.goal_check or args.recovery or args.memory) and args.mode != "alfworld":
        parser.error("纠错和记忆选项仅适用于 ALFWorld")
    if args.memory and args.no_alf_memory:
        parser.error("不能同时启用和关闭记忆")
    if args.evolve and (args.recovery or args.goal_check):
        parser.error("--evolve 使用内置反思与验证，请单独运行手写规则对照")
    if args.alf_history < 1:
        parser.error("--alf-history 必须为正整数")
    if args.max_steps is None:
        args.max_steps = 80 if args.mode == 'alfworld' else 30
    if args.episodes < 1 or args.max_steps < 1:
        parser.error("--episodes 和 --max-steps 必须大于零")
    if args.mode == "mock" and args.save_hook:
        parser.error("模拟模式不可连接正式 save_skill；请用真实 ALFWorld 任务保存 Skill")

    if args.evolve:
        if args.mode != "alfworld" or args.search_hook or args.extract_hook or args.save_hook or args.graph:
            parser.error("--evolve 使用内置 ALFWorld 钩子")
        from closed_loop import daily
        daily(args)
        return
    if args.skills_dir:
        from skill_tools import store
        store.configure(args.skills_dir)
    if args.graph:
        from environments.mock import MockEnvironment
        graph = build_graph(MockEnvironment(), SkillHooks(), choose_first_legal_action, args.max_steps)
        print(graph.get_graph().draw_mermaid())
        return
    try:
        miniwob_config = None
        if args.mode == "miniwob":
            import yaml
            miniwob_config = yaml.safe_load(args.miniwob_config.read_text(encoding="utf-8"))
            if not isinstance(miniwob_config, dict):
                raise ValueError("MiniWoB config must be a mapping")
            allowed = {"wait_ms", "episode_timeout_ms", "data_mode"}
            if set(miniwob_config) - allowed:
                raise ValueError("Unknown MiniWoB configuration keys")
            if not args.skills_dir:
                from skill_tools import store
                store.configure(Path(__file__).parent / "data" / "miniwob-skills")
        environment = create_environment(args.mode, config_path=args.alfworld_config,
                                         data_dir=args.alfworld_data, split=args.split,
                                         task=args.task, seed=args.seed, miniwob_config=miniwob_config)
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    try:
        hooks = SkillHooks(args.search_hook, args.extract_hook, args.save_hook)
        chooser = choose_first_legal_action if args.mode == "mock" else choose_action_with_deepseek
        reflector = None
        if args.mode == "alfworld":
            from policies.reflection import reflect
            reflector = reflect

            def chooser(state):
                return choose_action_with_deepseek(dict(state, history_limit=args.alf_history,
                                                        use_memory=not args.no_alf_memory))
        graph = build_graph(environment, hooks, chooser, args.max_steps, reflector=reflector,
                            recovery=args.recovery, goal_check=args.goal_check)
        for episode in range(1, args.episodes + 1):
            # Two graph nodes run per attempt, plus initialization, retrieval, injection, and finish.
            result = graph.invoke({}, config={"recursion_limit": args.max_steps * 2 + 10})
            log_path = save_run(result, args.log_dir, episode)
            print(json.dumps({"episode": episode, "task": result["task"], "status": result["status"],
                              "steps": result["step_count"], "skill_status": result["skill_status"],
                              "log": str(log_path)}, ensure_ascii=False))
    finally:
        environment.close()


if __name__ == "__main__":
    main()
