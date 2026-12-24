"""Measure frozen production snapshots. Never train on the evaluation split."""
from concurrent.futures import ProcessPoolExecutor
import json
from train import HERE, ROOT, OPTIONS, read, write, snapshot, Path
from closed_loop import episode, publish
from loop_report import audit
from loop_support import scoring_view
from skill_quality import compare


def folder(i):
    return next((ROOT/str(i)/'loop').iterdir())


def sandbox(n, dest):
    # Diagnostic only: latest reviewed batch per family. No test-based selection.
    for k in (1,2,3):
        for i in reversed(range(k,n+1,3)):
            f=folder(i)
            if (f/'plan.json').exists():
                publish(f,dest,read(f/'plan.json')['skills'],read(f/'decision.json'),trial=True)
                break
    return snapshot(dest)


def evaluate(n, diagnostic=False):
    plan=read(HERE/'plan.json')
    test=plan['test'][-6:] if diagnostic else plan['test']
    base=ROOT/('diagnostic' if diagnostic else 'eval')/str(n)
    lib=base/'frozen'
    lib.mkdir(parents=True,exist_ok=True)
    if diagnostic:
        catalog=snapshot(lib) or sandbox(n,lib)
    else:
        catalog=read(ROOT/f'stage{n}.json')
        for s in catalog:
            write(lib/(s['id']+'.json'),s)
    assert snapshot(lib)==catalog
    opts=dict(OPTIONS,library=str(lib),split='valid_unseen')
    previous=next((k for k in range(0,n,3) if not diagnostic and read(ROOT/f'stage{k}.json')==catalog),None)
    if previous is not None:
        write(base/'metrics.json',dict(read(base.parent/str(previous)/'metrics.json'),reuse=previous))
        return
    def baseline(t):
        return Path('logs/ablation')/t/'search'/'result.json'
    jobs=[]
    for _,t in test:
        if catalog or not baseline(t).exists():
            jobs.append((base/t,opts,t,None))
    with ProcessPoolExecutor(5) as pool:
        list(pool.map(episode,jobs))
    rows=[]
    for case,t in test:
        path=base/t/'result.json'
        r=audit(path if path.exists() else baseline(t))
        if baseline(t).exists():
            ref=audit(baseline(t))
            compare(ref,r)
            assert not ref['retrieved_skill_ids']
        assert r['task_id']==t and not r['skill_errors'] and r['split']=='valid_unseen'
        if catalog:
            routing=read(base/t/f"run{r['attempt']}"/'routing.json')
            assert routing['selected']==r['retrieved_skill_ids']
        rows.append(dict(case=case,id=t,success=r['success'],steps=r['step_count'],
                         tokens=scoring_view(r)['tokens'],ids=r['retrieved_skill_ids']))
    assert snapshot(lib)==catalog
    write(base/'metrics.json',dict(skills=[s['name'] for s in catalog],rows=rows))


if __name__=='__main__':
    import sys
    for n in map(int,sys.argv[1:]):
        evaluate(n)
        if n:
            evaluate(n,True)
