from unittest import TestCase
from policies.skill_replay import compile_trace, propose

class ReplayTests(TestCase):
    def test_grounding(self):
        skill=dict(id='skill-0001',steps=['handle'])
        def row(i,cmd,feedback):
            return dict(action=cmd,step=i,valid=True,feedback=feedback)
        src=dict(task='put a hot mug in cabinet.',task_id='learn',success=True,
                 retrieved_skills=[skill],trace=[
                 row(1,'take mug 3 from desk 2','You pick up the mug 3.'),
                 row(2,'heat mug 3 with microwave 7','You heat the mug 3.'),
                 row(3,'move mug 3 to cabinet 1','You move the mug 3 to the cabinet 1.')])
        pattern=compile_trace(src)
        self.assertEqual(pattern['tool'],'microwave')
        self.assertIsNone(compile_trace(dict(src,success=False)))
        state=dict(task='heat some potato and put it in bowl.',retrieved_skills=[skill],
                   trace=[row(1,'take potato 5 from table 2','You pick up the potato 5.')],
                   allowed_actions=['go to microwave 4','go to bowl 1'])
        self.assertEqual(propose(pattern,state),'go to microwave 4')
        self.assertIsNone(propose(pattern,dict(state,retrieved_skills=[])))
        self.assertIsNone(propose(pattern,dict(state,allowed_actions=['go to bowl 1'])))
        self.assertIsNone(propose(pattern,dict(state,task='cool some potato and put it in bowl.')))
        state['trace'].append(row(2,'heat potato 5 with microwave 4','You heat the potato 5.'))
        self.assertEqual(propose(pattern,state),'go to bowl 1')


    def test_legacy_merge_retests_only_supported_draft(self):
        from unittest.mock import patch
        from closed_loop import review_drafts
        from skill_tools.schemas import Skill, SaveOutput
        old=Skill(id='skill-0001',name='carry',description='legacy',steps=['old'])
        draft=dict(name='carry',description='new',steps=['take'],source_steps=[2],
                   evidence=[dict(step=2,action='take',feedback='held')])
        v=SaveOutput(duplicate_ids=[old.id],name='carry',description='blend',steps=['old','take'])
        with patch('closed_loop.candidates',return_value=[old]), patch('closed_loop.review_duplicates',return_value=(v,[old.id])):
            candidate,=review_drafts([draft])
            self.assertEqual(candidate['id'],old.id)
            self.assertEqual(candidate['steps'],['take'])
            self.assertFalse(review_drafts([dict(draft,source_steps=[3])]))
            self.assertFalse(review_drafts([dict(draft,evidence=[])]))
