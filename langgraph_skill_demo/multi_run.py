import os
from pathlib import Path
import evolution as e
from evolution import read,write,CASES,SOURCE,store,llm,SkillHooks
from multi_extract import extract_skills

ROOT=Path('logs/multi_v1')
MASKS=('none','A','B','AB','auto')

def prepare(k):
    f=ROOT/k
    f.mkdir(exist_ok=True,parents=True)
    if (f/'library.json').exists():
        return
    src=SOURCE/k/CASES[k]/'episode.json'
    r=read(src)
    assert r['success']
    write(f/'source.json',r)
    os.environ['DEEPSEEK_LOG_PATH']=str(f/'extract.jsonl')
    with llm.batch_client():
        parts=SkillHooks(extract='multi_extract:extract_skills').extract_skill(r['task'],r['trace'])
    write(f/'parts.json',parts)
    if len(parts)<2:
        raise ValueError(k+' insufficient parts')
    library=[]
    store.configure(f/'skills')
    for i,p in enumerate(parts):
        s=store.Skill(id=f'skill-{i+1:04}',**p)
        store.save(s)
        library.append(s.model_dump())
    write(f/'library.json',library)

def execute(job):
    k,m=job
    lib=read(ROOT/k/'library.json')
    def setup(attempt):
        for s in lib:
            store.save(store.Skill(**s))
        h=SkillHooks(search='a_module:search_skill')
        if m!='auto':
            h.search=lambda task:[s for x,s in zip('AB',lib) if x in m]
        return h
    e.ROOT=ROOT
    e.execute((k,'test',m),setup)

if __name__=='__main__':
    os.umask(0o077)
    e.parallel(prepare,CASES,3)
    e.parallel(execute,[(k,m) for m in MASKS for k in CASES],6)
