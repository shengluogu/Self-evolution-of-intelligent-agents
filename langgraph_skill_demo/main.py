"""CLI assembly. Environment, agent and skill components are independent."""
from __future__ import annotations
import argparse
from functools import partial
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
    parser.add_argument("--max-steps", type=int, default=30)
    parser.add_argument("--recovery", action="store_true", help="ALFWorld 纠错提取与受阻重检索")
    parser.add_argument("--goal-check", action="store_true", help="检查 ALFWorld 取放任务的加热或冷却前置条件")
    parser.add_argument("--memory", action="store_true", help="根据本局反馈记录已探索位置和物品")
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
    args = parser.parse_args()
    if (args.recovery or args.goal_check or args.memory) and args.mode != "alfworld":
        parser.error("--recovery、--memory 和 --goal-check 仅适用于 --mode alfworld")
    if args.episodes < 1 or args.max_steps < 1:
        parser.error("--episodes 和 --max-steps 必须大于零")
    if args.mode == "mock" and args.save_hook:
        parser.error("模拟模式不可连接正式 save_skill；请用真实 ALFWorld 任务保存 Skill")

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
        if args.memory:
            chooser = partial(choose_action_with_deepseek, memory=True)
        graph = build_graph(environment, hooks, chooser, args.max_steps,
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
