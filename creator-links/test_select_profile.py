import unittest
from select_profile_proposal import choose


def proposal(id=8496821, number=83, repo=1, draft=True):
    return {"number":number,"state":"open","draft":draft,"base":{"ref":"main"},
            "head":{"ref":"creator-links/contribution-"+"a"*64,"sha":"b"*40,"repo":{"id":repo}},"user":{"id":id}}


class Selection(unittest.TestCase):
    def test_owner_publishes_and_others_validate_only(self):
        for user, publish in [(8496821,True),(123,False)]:
            result=choose([[proposal(user)]],[],1)
            self.assertEqual(result["inputs"],{"pull_request":"83","commit":"b"*40,"site":"creator-profiles","publish":publish})
        self.assertTrue(choose([[proposal(123)]],[],1,{123})["inputs"]["publish"])
        self.assertFalse(choose([[proposal(123)]],[],1,{456})["inputs"]["publish"])
        self.assertIsNone(choose([[proposal(repo=2),proposal(draft=False)]],[],1,{123}))

    def test_attempts_and_active_runs_do_not_repeat(self):
        title="Creator profiles #83 @"+"b"*40+" (publish)"
        for status in ["queued","in_progress","completed"]:
            self.assertIsNone(choose([[proposal()]], [{"workflow_runs":[{"status":status,"display_title":title}]}],1))
        self.assertEqual(choose([[proposal(number=84),proposal()]],[],1)["inputs"]["pull_request"],"83")

    def test_stale_publication_requires_current_authorization_and_marker(self):
        from stale_retry import MARKER, PUBLISH_STEPS
        title="Creator profiles #83 @"+"b"*40+" (publish)"
        attempt={"id":1,"display_title":title,"status":"completed","conclusion":"failure",
                 "head_branch":"main","head_sha":"c"*40,"event":"workflow_dispatch","run_attempt":1}
        jobs={"1":[{"conclusion":"failure","steps":[
            {"name":PUBLISH_STEPS["Creator profiles"],"conclusion":"failure"},
            {"name":MARKER,"conclusion":"success"}]}]}
        runs=[{"workflow_runs":[attempt]}]
        self.assertTrue(choose([[proposal(123)]],runs,1,{123},"d"*40,jobs)["inputs"]["publish"])
        self.assertFalse(choose([[proposal(123)]],runs,1,set(),"d"*40,jobs)["inputs"]["publish"])
        self.assertIsNone(choose([[proposal(123)]],runs,1,{123},"c"*40,jobs))
        jobs["1"][0]["steps"][1]["conclusion"]="skipped"
        self.assertIsNone(choose([[proposal(123)]],runs,1,{123},"d"*40,jobs))
