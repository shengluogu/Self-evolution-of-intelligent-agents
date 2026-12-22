import csv,json,os
from multi_run import ROOT,CASES,MASKS,read,write,llm
from skill_quality import score_group as attribute
from policies.alfworld_memory import build_memory

def report():
    rows=[]
    scores={}
    doc=['# ALFWorld 多技能验证','','每类从 quality_v4 的成功轨迹提炼，使用另一场景配对。deepseek-flash，80 步，24 步历史和结构化记忆。固定组不调用检索模型，自动组只在开头检索。','',
         '四组固定注入按全部加入顺序平均边际收益，正值表示节省。存在失败则只评价成功贡献。单次观察不作稳定性推断。自动组单列，含检索开销。','']
    for k in CASES:
        f=ROOT/k
        lib=read(f/'library.json')
        pair={}
        doc+=['## '+k,'']+[f'{s["id"]} · {s["name"]} · {s["description"]}' for s in lib]+['','|组|注入|成功|步数|Token|','|---|---|---|---|---|']
        for m in MASKS:
            p=f/'test'/m
            r=read(p/'episode.json')
            assert r['task_id']!=read(f/'source.json')['task_id']
            path=p/('run'+str(r['attempt']))/'api.jsonl'
            calls=[json.loads(l) for l in path.read_text().splitlines()]
            assert sum(c['schema']=='SearchOutput' and not c['error'] for c in calls)==int(m=='auto')
            i=0
            ids=r['retrieved_skill_ids']
            for c in calls:
                if c['schema']!='ActionChoice':continue
                data=json.loads(c['request']['messages'][1]['content'])
                assert [s['id'] for s in data['skills']]==ids
                assert data['skills']==[{a:b for a,b in s.items() if a not in ('source_task','source_steps','evidence')} for s in lib if s['id'] in ids]
                assert len(data['history'])==min(i,24)
                assert data['episode_memory']==build_memory(r['trace'][:i],data['allowed_actions'])
                i+=int(not c['error'])
            assert i==r['step_count']
            if m!='auto':
                pair[frozenset(s['id'] for x,s in zip('AB',lib) if x in m)]=r
            rows.append(dict(family=k,arm=m,**{a:r[a] for a in ('task_id','task','success','status','step_count','tokens','seconds','retrieved_skill_ids')},api=str(path.relative_to(ROOT))))
            doc.append(f'|{m}|{ids}|{r["success"]}|{i}|{r["tokens"]}|')
        scores[k]=attribute(pair)
        doc+=['','|技能|成功贡献|节省步数|节省 Token|','|---|---|---|---|']
        for sid,v in scores[k].items():
            doc.append('|'+sid+'|'+'|'.join(map(str,v.values()))+'|')
        doc+=['']
    with (ROOT/'runs.csv').open('w',encoding='utf-8-sig',newline='') as fp:
        w=csv.DictWriter(fp,fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    write(ROOT/'scores.json',scores)
    (ROOT/'README.md').write_text(chr(10).join(doc))
    assert all(os.environ['DEEPSEEK_API_KEY'].encode() not in p.read_bytes() for p in ROOT.rglob('*') if p.is_file())
    print(chr(10).join(doc))

if __name__=='__main__':
    report()
