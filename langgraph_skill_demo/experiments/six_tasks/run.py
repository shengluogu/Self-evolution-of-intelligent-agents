"""Run frozen six-family evaluation. Only training scenes enter prepare()."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from closed_loop import read,write,episode,prepare,store
from experience import history

HERE=Path(__file__).resolve().parent
LOG=Path('logs/six_tasks')
DATA=Path.home()/'.cache/alfworld/json_2.1.1'

def opts(c,split):
    return dict(config='config/alfworld_text.yaml',data='~/.cache/alfworld',split=split,history=24,memory=True,limit=30,library=str(LOG/c/'library'))

def attempt(job):
    try:
        episode(job)
    except RuntimeError:
        if not all(read(job[0]/f'run{i}'/'episode.json')['status']=='model_error' for i in range(1,4)):
            raise
        print('Excluded incomplete arm',job[0])

def extract(case):
    opts_seen=opts(case,'valid_seen')
    folder=LOG/case/'extract'
    folder.mkdir(parents=True,exist_ok=True)
    store.configure(opts_seen['library'])
    samples=[read(LOG/case/t/'none/result.json') for t in read(HERE/'plan.json')[case]['valid_seen']]
    source=next((r for r in reversed(samples) if r['success']),None)
    if source is None:
        return case,dict(source=None,skills=[])
    for sample in samples:
        history(opts_seen['library'],sample,record=True)
    skills=prepare(folder,source,opts=opts_seen)
    return case,dict(source=source['task_id'],skills=skills)

if __name__=='__main__':
    path=HERE/'plan.json'
    plan=read(path)
    jobs=[(LOG/c/t/'none',opts(c,s),t,[]) for s in ['valid_seen','valid_unseen'] for c in plan for t in plan[c][s]]
    with ProcessPoolExecutor(6) as pool:
        list(pool.map(attempt,jobs))
        frozen=HERE/'skills.json'
        if not frozen.exists():
            write(frozen,dict(pool.map(extract,plan)))
        skills=read(frozen)
        jobs=[(LOG/c/t/'multi',opts(c,'valid_unseen'),t,skills[c]['skills'])
              for c in plan for t in plan[c]['valid_unseen']]
        old = read(HERE.parent/'experience/results.json')
        for c,t in read(HERE.parent/'paired_check/plan.json'):
            config = dict(opts(c,'valid_unseen'),library='logs/paired_check/empty')
            for tag,items in [('none',[]),('multi',old[c]['skills'])]:
                jobs.append((Path('logs/paired_check')/t/tag,config,t,items))
        list(pool.map(attempt,jobs))
