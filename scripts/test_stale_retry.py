import unittest
from select_cache_proposal import choose
from stale_retry import MARKER, PUBLISH_STEPS, retryable_attempts

TITLE = "Cache proposal #8 @" + "b" * 40 + " (publish)"
BASE = "a" * 40
OLD = "c" * 40

def run(id=1, base=OLD, **kw):
    return dict(id=id, head_sha=base, head_branch="main",
                run_attempt=1, event="workflow_dispatch", conclusion="failure",
                status="completed", display_title=TITLE, **kw)

def job(marker="success", step="failure", before="success"):
    steps = [{"name": "Obtain publisher token", "conclusion": before},
             {"name": PUBLISH_STEPS["Cache proposal"], "conclusion": step}]
    if marker is not None:
        steps.append({"name": MARKER, "conclusion": marker})
    return {"conclusion":"failure", "steps":steps}

class Retry(unittest.TestCase):
    def test_only_proven_stale_failure(self):
        for marker in ["success", None]:
            self.assertTrue(retryable_attempts(TITLE,[run()],BASE,{"1":[job(marker)]}))
        for evidence in [{}, {"1":[job("skipped")]}, {"1":[job(step="skipped")]},
                         {"1":[job(before="failure")]}]:
            self.assertFalse(retryable_attempts(TITLE,[run()],BASE,evidence))

    def test_bounded_per_base_and_no_success_or_reruns(self):
        evidence = {str(i): [job()] for i in range(1,4)}
        r1,r2,r3 = run(),run(2, "d"*40),run(3,"e"*40)
        self.assertTrue(retryable_attempts(TITLE,[r1,r2],BASE,evidence))
        self.assertFalse(retryable_attempts(TITLE,[r1,r2,r3],BASE,evidence))
        self.assertFalse(retryable_attempts(TITLE,[r1,r2],"d"*40,evidence))
        self.assertFalse(retryable_attempts(TITLE,[r1,run(2)],BASE,evidence))
        for field,value in [("conclusion","success"),("run_attempt",2),
                            ("event","push"),("head_branch","testing")]:
            self.assertFalse(retryable_attempts(TITLE,[dict(r1,**{field:value})],BASE,evidence))

    def test_current_draft_authorization_and_exact_head(self):
        pr={"number":8,"state":"open","draft":True,"user":{"id":17},"base":{"ref":"main"},
            "head":{"ref":"cache-proposal/danbooru/"+"a"*64,"sha":"b"*40,"repo":{"id":42}}}
        def selected(p=pr, approved={17}):
            return choose([[p]],[{"workflow_runs":[run()]}],42,approved,BASE,{"1":[job()]})
        self.assertIsNotNone(selected())
        self.assertIsNone(selected(approved=set()))
        self.assertIsNone(selected(dict(pr,state="closed")))
        self.assertIsNone(selected(dict(pr,draft=False)))
