import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import json
import unittest
from unittest.mock import patch

from publish_contribution import candidate_manifest
from validate_contribution import ENTRIES, FORMAT, HEADER, entries, parse_archive, sha, site_digest, verify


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


def shard(*posts, site="sample", literal_url=None, md5s=None, urls=None):
    meta = json.dumps({"format": FORMAT, "version": 2, "booru": site,
                       "exported": 0, "fill": [], "urls": [{"prefix": "https://media.example.com/", "suffix": ext, "sharded": False} for ext in (".jpg", ".mp4", ".GIF")]}).encode()
    url = (literal_url or "").encode()
    md5s = md5s or {}
    body = HEADER + b"\n" + b"".join(
        site.encode() + b"\t" + str(post).encode() + b"\t" + md5s.get(post, "").encode() + b"\t" + (urls or {}).get(post, url) + b"\t\t\t0\n" for post in posts)
    data = make_7z(dict(zip(ENTRIES, (meta, b"fixture\n", body))))
    fname = f"v2-sample-{sha(data)}.7z"
    return fname, data


class Contribution(unittest.TestCase):
    def evaluate(self, replacement, *, stale=False, bad_hash=False, wrong_site=False,
                 literal_url=None, aggregate_bad=False, old_md5s=None, new_md5s=None, site_base=None, other_changed=False, old_urls=None, new_urls=None):
        before = [shard(1, 2, md5s=old_md5s, urls=old_urls), shard(8, 9, md5s=old_md5s, urls=old_urls)]
        add = [shard(*group, site="other" if wrong_site else "sample", literal_url=literal_url, md5s=new_md5s, urls=new_urls)
               for group in replacement]
        index = [{"file": name, "sha256": sha(data), "bytes": len(data), "posts": n}
                 for (name, data), n in zip(before, [2, 2])]
        before_manifest = {"format": FORMAT, "version": 2, "packs": [
            {"booru": None, "files": [] if aggregate_bad else list(index)},
            {"booru": "sample", "posts": 4, "files": index},
        ]}
        original_sha = sha(json.dumps(before_manifest).encode())
        if other_changed:
            another = {"file": "v2-other-" + "a"*64 + ".7z", "posts": 1, "bytes": 1, "sha256": "a"*64}
            before_manifest["packs"][0]["files"].append(another)
            before_manifest["packs"].append({"booru": "other", "posts": 1, "files": [another]})
        manifest = json.dumps(before_manifest).encode()
        proposal = {"site": "sample", "baseManifestSha256": "0"*64 if stale else original_sha,
                    "replace": [before[0][0]], "archives": [n for n, _ in add]}
        if site_base is not None:
            proposal["baseSiteSha256"] = site_digest(n for n, _ in before) if site_base else "0"*64
        proposal = json.dumps(proposal).encode()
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
        self.assertEqual((result["basePosts"], result["candidatePosts"], result["candidateTags"]), (4, 6, 3))

    def test_other_site_change_accepts_exact_site_pack_but_not_stale_same_site(self):
        report = self.evaluate([[1, 2, 3]], other_changed=True, site_base=True)
        self.assertEqual(report["candidatePosts"], 5)
        self.assertNotEqual(report["baseManifestSha256"], "0"*64)
        with self.assertRaisesRegex(ValueError, "published site pack changed"):
            self.evaluate([[1, 2, 3]], stale=True, site_base=False)

    def test_hash_counts_across_retained_and_new_shards(self):
        result = self.evaluate(
            [[1], [2, 3, 4]],
            old_md5s={1: "f" * 32, 8: "a" * 32, 9: "legacy-invalid"},
            new_md5s={1: "A" * 32, 2: "a" * 32, 3: "b" * 32},
        )
        self.assertEqual(result["candidatePosts"], 6)
        self.assertEqual(result["candidateHashCounts"], {"uniqueFiles": 2, "postsWithoutMd5": 2})

    def test_media_counts_across_retained_and_new_shards(self):
        result = self.evaluate([[1, 2, 3]],
            old_md5s={1: "a"*32, 8: "b"*32, 9: "c"*32},
            new_md5s={1: "a"*32, 2: "d"*32, 3: "e"*32},
            old_urls={1: b"@2", 8: b"@0", 9: b"@9"},
            new_urls={1: b"@1", 2: b"@2"})
        self.assertEqual(result["candidateMediaCounts"], {"images": 1, "videos": 1, "gifs": 1, "unknown": 2})

    def test_proposed_invalid_md5_still_fails_strict_validation(self):
        with self.assertRaisesRegex(ValueError, "invalid MD5 field"):
            self.evaluate([[1, 2]], new_md5s={1: "invalid"})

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

    def test_only_the_pinned_published_tbib_posts_member_can_exceed_standard_cap(self):
        _, data = shard(1, site="tbib")
        digest = sha(data)
        with patch.dict(ENTRIES, {b"posts.tsv": len(HEADER)}), \
                patch("validate_contribution.LEGACY_TBIB_SHA", digest):
            with self.assertRaisesRegex(ValueError, "expanded member exceeds limit"):
                parse_archive("tbib", data, strict=True, published_sha=digest)
            with self.assertRaisesRegex(ValueError, "expanded member exceeds limit"):
                parse_archive("tbib", data, strict=False)
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                parse_archive("tbib", data + b"!", strict=False, published_sha=digest)
            ids, _, _ = parse_archive("tbib", data, strict=False, published_sha=digest)
            self.assertEqual(ids, {b"1"})
            with patch("validate_contribution.LEGACY_TBIB_POSTS_SIZE", len(HEADER)), \
                    self.assertRaisesRegex(ValueError, "expanded member exceeds limit"):
                parse_archive("tbib", data, strict=False, published_sha=digest)
            with patch.dict(ENTRIES, {b"tags.txt": 1}), \
                    self.assertRaisesRegex(ValueError, "expanded member exceeds limit"):
                parse_archive("tbib", data, strict=False, published_sha=digest)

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
            {"booru": "other", "posts": 7, "tags": 5, "files": [other], "mediaCounts": {},
             "hashCounts": {"uniqueFiles": 5, "postsWithoutMd5": 1}},
        ]}
        plan = {"site": "sample", "candidatePosts": 4, "candidateTags": 3,
                "candidateHashCounts": {"uniqueFiles": 2, "postsWithoutMd5": 1},
                "candidateMediaCounts": {"images": 1, "videos": 1, "gifs": 0, "unknown": 2},
                "replace": ["drop.7z"], "archives": [new]}
        report = candidate_manifest(before, plan, 11)
        aggregate, changed, retained = report["packs"]
        self.assertEqual((aggregate["posts"], aggregate["tags"], aggregate["files"]), (11, 8, [keep, new, other]))
        self.assertNotIn("hashCounts", aggregate)
        self.assertNotIn("mediaCounts", aggregate)
        self.assertEqual(changed["mediaCounts"], plan["candidateMediaCounts"])
        self.assertEqual(changed["hashCounts"], plan["candidateHashCounts"])
        self.assertEqual(changed["fill"], before["packs"][1]["fill"])
        self.assertEqual(retained, before["packs"][2])
        self.assertIn("mediaCounts", before["packs"][1])
        before["packs"][2]["mediaCounts"] = {"images": 3, "videos": 0, "gifs": 1, "unknown": 3}
        report = candidate_manifest(before, plan, 11)
        self.assertEqual(report["packs"][0]["mediaCounts"], {"images": 4, "videos": 1, "gifs": 1, "unknown": 5})
        plan["candidateMediaCounts"]["images"] = 2
        with self.assertRaisesRegex(ValueError, "invalid validated media counts"):
            candidate_manifest(before, plan, 11)


if __name__ == "__main__":
    unittest.main()
