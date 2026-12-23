"""Offline only: no walkthrough information enters an agent request."""
import json
import re
from collections import Counter
from pathlib import Path
from loop_report import audit
from loop_support import scoring_view
from skill_quality import actions
from policies.reflection import command
from promotion import evaluate
from run import DATA, HERE, LOG, read, write


def metrics(run):
    target = run['game'].split('-')[1].lower()
    first = None
    wrong = tool_errors = 0
    diag = actions(run)
    for i, step in enumerate(run['trace'], 1):
        take = re.match(r'you pick up the ([a-z]+) [0-9]+', step['feedback'].lower())
        if take and step['valid']:
            if take[1] == target:
                first = first or i
            else:
                wrong += 1
        if step['step'] in diag['invalid'] and command(step).startswith(('heat ', 'clean ', 'cool ', 'use ')):
            tool_errors += 1
    assert first or not run['success']
    return dict(success=run['success'], attempt=run['attempt'], steps=run['step_count'], first=first,
                after=run['step_count']-first if first else None, wrong=wrong,
                tool_errors=tool_errors, repeats=len(diag['potential_loops']),
                tokens=run['tokens'], adjusted=scoring_view(run)['tokens'])


def main():
    plan = read(HERE/'plan.json')
    skills = read(HERE/'skills.json')
    old = read(HERE.parent/'experience/results.json')
    trials = read(HERE.parent/'paired_check/plan.json')
    training = {}
    for case, split in plan.items():
        trials.extend((case,t) for t in split['valid_unseen'])
        training[case] = []
        for t in split['valid_seen']:
            r = audit(LOG/case/t/'none/result.json')
            assert r['split']=='valid_seen' and r['task_id']==t and not r['retrieved_skill_ids']
            training[case].append(dict(trial=t,success=r['success'],steps=r['step_count'],tokens=r['tokens']))
    assert len({t for _,t in trials})==30 and set(Counter(c for c,_ in trials).values())=={5}
    files = {p.parent.name:p for p in (DATA/'valid_unseen').glob('*/*/game.tw-pddl')}
    rows, pairs, excluded = [], [], []
    for c,t in trials:
        path = LOG/c/t if c in plan else Path('logs/paired_check')/t
        if not all((path/tag/'result.json').exists() for tag in ('none','multi')):
            record = dict(case=c,trial=t,reference=len(read(files[t])['walkthrough']))
            for tag in ('none','multi'):
                arm = path/tag
                if (arm/'result.json').exists():
                    record[tag] = metrics(audit(arm/'result.json'))
                else:
                    runs = [read(arm/f'run{i}'/'episode.json') for i in range(1,4)]
                    assert all(r['task_id']==t and r['status']=='model_error' for r in runs)
                    record[tag] = dict(status='model_error',steps=[r['step_count'] for r in runs])
            excluded.append(record)
            continue
        a,b = [audit(path/tag/'result.json') for tag in ('none','multi')]
        assert a['task_id']==b['task_id']==t and a['task']==b['task']
        assert all(x['split']=='valid_unseen' and not x['skill_errors'] for x in (a,b))
        expected = (skills if c in plan else old)[c]['skills']
        assert not json.loads(a['agent_context']) and json.loads(b['agent_context'])==expected
        if expected:
            pairs.append((scoring_view(a),scoring_view(b)))
        else:
            assert a['trace'][0]['observation']==b['trace'][0]['observation']
        rows.append(dict(case=c,trial=t,task=a['task'],injected=bool(expected),reference=len(read(files[t])['walkthrough']),
                         none=metrics(a),multi=metrics(b)))
    assert len({r['model'] for pair in pairs for r in pair})==1
    gate = evaluate(pairs)
    gate.pop('evidence')
    write(HERE/'results.json',dict(training=training,model=a['model'],rows=rows,excluded=excluded,active_gate=gate))


if __name__=='__main__':
    main()
