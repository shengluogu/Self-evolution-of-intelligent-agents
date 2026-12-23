"""Use the archived policy for --baseline and the working tree otherwise."""
import sys
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from experiments.search_check.compare import ROOT, HERE as SEARCH, skills, read, write, episode

HERE = Path(__file__).resolve().parent
LOG = Path('logs/ablation')
ARMS = ('base','skill','search','both')


def cases():
    frozen = skills()
    excluded = {x['trial'] for x in read(SEARCH.parent/'six_tasks/results.json')['excluded']}
    for group, trials in read(SEARCH/'plan.json').items():
        for c,t in trials:
            if t in excluded:
                continue
            old = ROOT/t/'old'
            if group=='earlier':
                old = (Path('logs/paired_check')/t if c in ('heat','light','two')
                       else Path('logs/six_tasks')/c/t)/'multi'
            both = ROOT/t/'new'
            base = old.parent/'none' if group=='earlier' else LOG/t/'base'
            if not frozen[c]:
                # No possible skill contrast. Use one observation per distinct policy.
                yield group,c,t,dict(base=old,search=both)
            else:
                yield group,c,t,dict(base=base,skill=old,search=LOG/t/'search',both=both)


if __name__=='__main__':
    arm = 'base' if '--baseline' in sys.argv else 'search'
    opts = dict(config='config/alfworld_text.yaml',data='~/.cache/alfworld',split='valid_unseen',
                history=24,memory=True,limit=30,library=str(LOG/'empty'))
    jobs = [(paths[arm],opts,t,[]) for _,_,t,paths in cases() if LOG in paths[arm].parents]
    with ProcessPoolExecutor(3 if arm=='base' else 6) as pool:
        list(pool.map(episode,jobs))
