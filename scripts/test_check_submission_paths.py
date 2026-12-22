import unittest

from check_submission_paths import check_head, check_paths


class CheckSubmissionPathsTests(unittest.TestCase):
    archive = "submissions/danbooru/v2-danbooru-" + "a" * 64 + ".7z"
    proposal = "submissions/danbooru/proposal.json"

    @staticmethod
    def added(filename):
        return {"filename": filename, "status": "added"}

    def test_exact_open_head(self):
        pr = {"state": "open", "base": {"ref": "main"},
              "head": {"sha": "a" * 40}, "changed_files": 2}
        check_head(pr, "a" * 40)
        for update in ({"state": "closed"}, {"changed_files": 122},
                       {"head": {"sha": "b" * 40}}, {"base": {"ref": "testing"}}):
            with self.assertRaises(ValueError):
                check_head(pr | update, "a" * 40)

    def test_one_site_across_pages(self):
        check_paths([[self.added(self.proposal)], [self.added(self.archive)]], "danbooru")

    def test_unrelated_paths_modifications_and_duplicate_entries(self):
        proposal = self.added(self.proposal)
        for payload in (
            [proposal, self.added(".github/workflows/example.yml")],
            [proposal, self.added(self.archive.replace("danbooru", "e621"))],
            [proposal, self.added(self.archive.replace(".7z", ".7z/extra"))],
            [proposal, {"filename": self.archive, "status": "modified"}],
            [proposal, proposal],
            [self.added(self.archive)],
        ):
            with self.assertRaises(ValueError):
                check_paths([payload], "danbooru")
