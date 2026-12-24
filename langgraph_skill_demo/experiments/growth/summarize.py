"""Summarise real publication decisions and separately labelled sandbox runs."""
import csv
from eval_growth import folder
from train import HERE, ROOT, LIB, read, write
from loop_report import audit, usage


def total(rows):
    return dict(n=len(rows),success=sum(x['success'] for x in rows),
                steps=sum(x['steps'] for x in rows),tokens=sum(x['tokens'] for x in rows),
                hits=sum(bool(x['ids']) for x in rows))


def main():
    plan=read(HERE/'plan.json')
    training=[]
    validations=set()
    tests={t for c,t in plan['test']}
    assert len(tests)==21 and len(set(plan['train']))==9
    for i,t in enumerate(plan['train'],1):
        f=folder(i)
        r=audit(f/'task/result.json')
        assert r['task_id']==t and r['split']=='valid_seen' and not r['skill_errors']
        d=read(f/'decision.json') if (f/'decision.json').exists() else {}
        gates=[dict(ids=x['ids'],positive=x['positive'],wins=x['gate']['wins'],
                    losses=x['gate']['losses'],probability=x['gate']['probability'],
                    status=x['gate']['status']) for x in d.get('tests',[])]
        validation=[]
        for p in sorted(f.glob('trial*/*/result.json')):
            v=audit(p)
            assert v['split']=='valid_seen' and v['task_id'] not in tests.union(plan['train'])
            validations.add(v['task_id'])
            validation.append(dict(id=v['task_id'],arm=p.parent.name,success=v['success'],steps=v['step_count']))
        def items(name):
            return read(f/name) if (f/name).exists() else []
        training.append(dict(i=i,task=r['task'],id=t,status=r['status'],steps=r['step_count'],
                             retrieved=r['retrieved_skill_ids'],history=len(items('experience.json').get('examples',[])) if items('experience.json') else 0,
                             extracted=len(items('extracted.json')),drafts=[x['name'] for x in items('drafts.json')],
                             gates=gates,incumbent=d.get("incumbent"),validation=validation,reason=d.get('reason'),published=d.get('published',{}),
                             active=read(ROOT/str(i)/'done.json')['active']))
    records=[r for p in (LIB/'experience').glob('*.json') for r in read(p)]
    assert {x['task_id'] for x in records}==set(plan['train'])
    stages=[]
    for n in [0,3,6,9]:
        m=read(ROOT/'eval'/str(n)/'metrics.json')
        assert {x['id'] for x in m['rows']}==tests
        diag=read(ROOT/'diagnostic'/str(n)/'metrics.json') if n else dict(skills=[],rows=m['rows'][-6:])
        assert [x['id'] for x in diag['rows']]==[t for c,t in plan['test'][-6:]]
        stages.append(dict(n=n,drafts=sum(len(x['drafts']) for x in training[:n]),
                           published=sum(len(x['published']) for x in training[:n]),
                           official=total(m['rows']),catalog=m['skills'],reused=m.get('reuse'),
                           sandbox=total(diag['rows']),sandbox_catalog=diag['skills'],sandbox_runs=diag['rows']))
    write(HERE/'results.json',dict(training=training,stages=stages,validation_scenes=len(validations),
        usage=usage(ROOT),baseline=read(ROOT/'eval/0/metrics.json')['rows'],
        changed={str(n):read(ROOT/'eval'/str(n)/'metrics.json')['rows'] for n in (3,6,9)
                 if 'reuse' not in read(ROOT/'eval'/str(n)/'metrics.json')}))
    with (HERE/"stages.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream)
        writer.writerow(["累计经历","累计候选","累计发布","在库数","命中题数","成功题数","测试题数","总步数","执行Token","其中加热步数","复用阶段"])
        for s in stages:
            rows=read(ROOT/"eval"/str(s["n"])/"metrics.json")["rows"]
            m=s["official"]
            writer.writerow([s["n"],s["drafts"],s["published"],len(s["catalog"]),m["hits"],m["success"],m["n"],m["steps"],m["tokens"],sum(x["steps"] for x in rows if x["case"]=="heat"),s["reused"]])
    for s in stages:
        print(s['n'],s['drafts'],s['published'],s['official'],s['sandbox'])


if __name__=='__main__':
    main()
