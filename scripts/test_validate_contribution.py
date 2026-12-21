import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import json
import unittest

from publish_contribution import candidate_manifest
from validate_contribution import ENTRIES, FORMAT, HEADER, entries, sha, verify


def make_7z(members):
    binary = shutil.which("7zz") or shutil.which("7z")
    with tempfile.TemporaryDirectory() as directory:
        for name, contents in members.items():
            path = Path(directory, os.fsdecode(name))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
        subprocess.run([binary, "a", "fixture.7z", "--", *map(os.fsdecode, members)],
                       cwd=directory, stdout=subprocess.DEVNULL, check=True)
        return Path(directory, "fixture.7z").read_bytes()


def shard(*posts, site="sample", literal_url=None):
    meta = json.dumps({"format": FORMAT, "version": 2, "booru": site,
                       "exported": 0, "fill": []}).encode()
    url = (literal_url or "").encode()
    body = HEADER + b"\n" + b"".join(
        site.encode() + b"\t" + str(post).encode() + b"\t\t" + url + b"\t\t\t0\n" for post in posts)
    data = make_7z(dict(zip(ENTRIES, (meta, b"fixture\n", body))))
    fname = f"v2-sample-{sha(data)}.7z"
    return fname, data


class Contribution(unittest.TestCase):
    def evaluate(self, replacement, *, stale=False, bad_hash=False, wrong_site=False,
                 literal_url=None, aggregate_bad=False):
        before = [shard(1, 2), shard(8)]
        add = [shard(*group, site="other" if wrong_site else "sample", literal_url=literal_url)
               for group in replacement]
        index = [{"file": name, "sha256": sha(data), "bytes": len(data), "posts": n}
                 for (name, data), n in zip(before, [2, 1])]
        manifest = json.dumps({"format": FORMAT, "version": 2, "packs": [
            {"booru": None, "files": [] if aggregate_bad else index},
            {"booru": "sample", "posts": 3, "files": index},
        ]}).encode()
        proposal = json.dumps({"site": "sample", "baseManifestSha256": "0"*64 if stale else sha(manifest),
                               "replace": [before[0][0]], "archives": [n for n, _ in add]}).encode()
        files = {("base", "booru-cache/manifest-v2.json"): manifest,
                 ("pr", "submissions/sample/proposal.json"): proposal}
        files.update({("base", "booru-cache/" + name): data for name, data in before})
        files.update({("pr", "submissions/sample/" + name): data + (b"!" if bad_hash else b"")
                      for name, data in add})
        def read(ref, path, maximum):
            out = files[ref, path]
            assert len(out) < maximum
            return out
        return verify("base", "pr", "sample", read)

    def test_accept_resharded_superset(self):
        result = self.evaluate([[1], [2, 3, "abc9"]])
        self.assertEqual((result["basePosts"], result["candidatePosts"], result["candidateTags"]), (3, 5, 3))

    def test_reject_more_posts_with_one_missing(self):
        with self.assertRaisesRegex(ValueError, "loses 1"):
            self.evaluate([[1, 3, 4, 5]])

    def test_reject_duplicate_in_retained_shard(self):
        with self.assertRaisesRegex(ValueError, "duplicate post ID across"):
            self.evaluate([[1, 2, 8]])

    def test_reject_other_failures(self):
        for conditions, message in [
            ({"stale": True}, "base manifest changed"),
            ({"bad_hash": True}, "digest mismatch"),
            ({"wrong_site": True}, "site mismatch"),
            ({"literal_url": "https://example.invalid/"}, "literal URL"),
            ({"aggregate_bad": True}, "references disagree"),
        ]:
            with self.subTest(conditions=conditions), self.assertRaisesRegex(ValueError, message):
                self.evaluate([[1, 2, 3]], **conditions)

    def test_reject_nonmember_without_writing(self):
        with self.assertRaisesRegex(ValueError, "unexpected"):
            entries(make_7z({b"nested/posts.tsv": b"fixture"}))


    def test_compose_manifest(self):
        keep = {"file": "retained.7z", "posts": 1}
        other = {"file": "other.7z", "posts": 7}
        new = {"file": "added.7z", "posts": 3}
        before = {"exported": 10, "packs": [
            {"booru": None, "hashCounts": {}, "mediaCounts": {}, "files": []},
            {"booru": "sample", "posts": 2, "tags": 1, "fill": [["sample", "", "old", 1]],
             "files": [{"file": "drop.7z", "posts": 1}, keep], "mediaCounts": {}, "hashCounts": {}},
            {"booru": "other", "posts": 7, "tags": 5, "files": [other], "mediaCounts": {}},
        ]}
        plan = {"site": "sample", "candidatePosts": 4, "candidateTags": 3,
                "replace": ["drop.7z"], "archives": [new]}
        report = candidate_manifest(before, plan, 11)
        aggregate, changed, retained = report["packs"]
        self.assertEqual((aggregate["posts"], aggregate["tags"], aggregate["files"]), (11, 8, [keep, new, other]))
        self.assertNotIn("hashCounts", aggregate)
        self.assertNotIn("mediaCounts", changed)
        self.assertEqual(changed["fill"], before["packs"][1]["fill"])
        self.assertEqual(retained, before["packs"][2])
        self.assertIn("mediaCounts", before["packs"][1])


if __name__ == "__main__":
    unittest.main()
