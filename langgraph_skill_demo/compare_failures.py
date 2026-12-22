"""Offline verification and comparison for ALFWorld failed-case replays."""
import csv
import json
from pathlib import Path

ROOT = Path("logs/quality_v2")
NAMES = {"clean/build":"清洗黄油刀","cool/build":"冷却苹果","cool/backup":"冷却碗",
         "heat/build":"加热苹果","heat/backup":"加热杯子",
         "light/without":"检查书（无技能）","light/with":"检查书（有技能）"}


def calls(file):
    return [json.loads(l) for l in file.read_text().splitlines()]


def tokens(rows):
    counts = [((r.get("response") or {}).get("usage") or {}).get("total_tokens") for r in rows]
    return sum(counts) if None not in counts else None


def summarize():
    rows=[]
    md=["# ALFWorld 失败任务复测","","deepseek-flash，同一实例、初始观察及技能输入。仅复跑旧版失败样本。","",
        "|任务|原版|新版|中途反思步号|末次反思|","|---|---|---|---|---|"]
    notes=[]
    for name in json.loads((ROOT/"manifest.json").read_text()):
        old_file=Path(name)
        key="/".join(old_file.parts[-3:-1])
        case=ROOT/key
        if not (case/"episode.json").exists():
            continue
        a,b=[json.loads(p.read_text()) for p in (old_file,case/"episode.json")]
        assert all(a[k]==b[k] for k in ("task","task_id","model","split","game","agent_context","retrieved_skill_ids"))
        assert a["trace"][0]["observation"]==b["trace"][0]["observation"]
        assert len(b["trace"])==b["step_count"]<=80
        old=calls(old_file.with_name("api.jsonl"))
        new=calls(case/f"attempt{b['attempt']}"/"api.jsonl")
        loops=[e for e in b["reflections"] if e["type"]=="loop"]
        finals=[e for e in b["reflections"] if e["type"]=="failure"]
        assert len(loops)<=2 and len(finals)==int(not b["success"])
        prompts=[json.loads(r["request"]["messages"][1]["content"]) for r in new if r["schema"]=="ActionChoice"]
        for e in loops:
            if "lessons" in e:
                assert any(e["lessons"] in p.get("reflection_advice",[]) for p in prompts)
        trigger=",".join(str(e["step"]) for e in loops) or "—"
        final="—" if not finals else "已记录" if "lessons" in finals[0] else "调用异常"
        status="成功" if b["success"] else "失败"
        md.append(f"|[{NAMES[key]}]({key}/episode.json)|失败 50|{status} {b['step_count']}|{trigger}|{final}|")
        rows.append(dict(case=key,task=b["task"],trial=b["task_id"],split=b["split"],
                         before_status=a["status"],after_status=b["status"],before_steps=a["step_count"],
                         after_steps=b["step_count"],success=b["success"],loops=trigger,terminal=final,
                         warning_calls=sum(["Repeated action without progress. Change strategy."] in p.get("reflection_advice",[]) for p in prompts),
                         before_tokens=tokens(old),after_tokens=tokens(new),before_seconds=a["seconds"],
                         after_seconds=b["seconds"],before_calls=len(old),after_calls=len(new),
                         reflection_tokens=tokens([r for r in new if r["schema"]=="Reflection"]),
                         skill_status=b["skill_status"],attempt=b["attempt"]))
        for e in b["reflections"]:
            notes.append(f"### {NAMES[key]} · {e['type']} · 第 {e['step']} 步\n\n"+e.get("cause",e.get("error",""))+"\n\n"+"\n".join("- "+x for x in e.get("lessons",[])))
    if rows:
        with (ROOT/"results.csv").open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.DictWriter(f,fieldnames=rows[0])
            w.writeheader()
            w.writerows(rows)
    wins=[r for r in rows if r["success"]]
    md += ["",f"已完成 {len(rows)}/7，其中 {len(wins)} 次成功，{sum(r['after_steps']>50 for r in wins)} 次在第 50 步以后成功。",
           "5 次为技能生成场景，2 次为同一灯光检查实例的无技能和有技能测试。不能当成全量成功率。",
           "前后同时改变步数与反思，且模型有随机性。Token 包含检索、提炼与反思，网络重试影响耗时。",
           "每项 attemptN 下保存 API 请求响应、事件和轨迹。生成技能隔离保存，失败反思见 failure.json。","",
           "## 反思原文（模型判断，可能有误）","",*notes]
    (ROOT/"README.md").write_text("\n".join(md)+"\n")


if __name__=="__main__":
    summarize()
