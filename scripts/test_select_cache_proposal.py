import unittest
from copy import deepcopy
from select_cache_proposal import choose, approved_writer_ids


class DispatcherTests(unittest.TestCase):
    def setUp(self):
        self.pr = {"number": 8, "state": "open", "draft": True, "user": {"id": 17},
                   "base": {"ref": "main"}, "head": {"ref": "cache-proposal/danbooru/" + "a" * 64,
                   "sha": "b" * 40, "repo": {"id": 42}}}
        self.run = {"display_title": "Cache proposal #8 @" + "b" * 40 + " (publish)",
                    "status": "completed"}

    def test_pending_exact_head(self):
        result = choose([[self.pr]], [{"workflow_runs": []}], 42, {17})
        self.assertEqual(result, {"ref": "main", "inputs": {
            "pull_request": "8", "commit": "b" * 40, "site": "danbooru", "publish": True}})
        self.assertIsNone(choose([[self.pr]], [{"workflow_runs": [self.run]}], 42, {17}))
        self.pr["head"]["sha"] = "c" * 40
        self.assertEqual(choose([[self.pr]], [{"workflow_runs": [self.run]}], 42, {17})["inputs"]["commit"], "c" * 40)

    def test_active_validator_and_oldest_eligible(self):
        later = deepcopy(self.pr)
        later["number"] = 9
        self.assertEqual(choose([[later], [self.pr]], [], 42, {17})["inputs"]["pull_request"], "8")
        self.assertEqual(choose([[self.pr, later]], [{"workflow_runs": [self.run]}], 42, {17})["inputs"]["pull_request"], "9")
        self.run["status"] = "queued"
        self.assertIsNone(choose([[later]], [{"workflow_runs": [self.run]}], 42, {17}))

    def test_manual_validation_is_not_publication(self):
        self.run["display_title"] = self.run["display_title"].replace("(publish)", "(validate)")
        self.assertIsNotNone(choose([[self.pr]], [{"workflow_runs": [self.run]}], 42, {17}))

    def test_auto_selection_requires_current_writer(self):
        collaborators = [[{"id": 17, "permissions": {"push": False}},
                          {"id": 18, "permissions": {"push": True}}]]
        approved = approved_writer_ids(collaborators)
        later = deepcopy(self.pr)
        later["number"], later["user"] = 9, {"id": 18}
        self.assertEqual(approved, {18})
        self.assertIsNone(choose([[self.pr]], [], 42, approved))
        self.assertEqual(choose([[self.pr, later]], [], 42, approved)["inputs"]["pull_request"], "9")

    def test_fork_non_draft_malformed_closed_or_wrong_base(self):
        for changed in [
            {"draft": False}, {"state": "closed"}, {"base": {"ref": "testing"}},
            {"head": dict(self.pr["head"], repo={"id": 43})},
            {"head": dict(self.pr["head"], repo=None)},
            {"head": dict(self.pr["head"], ref="main")},
            {"head": dict(self.pr["head"], sha="not-a-sha")},
        ]:
            with self.subTest(changed=changed):
                self.assertIsNone(choose([[dict(self.pr, **changed)]], [], 42, {17}))
