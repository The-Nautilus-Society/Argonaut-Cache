import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from recount_cache_hashes import FORMAT, MANIFEST, recount, sha, stats_present, with_counts
from validate_contribution import HEADER


class RecountTests(unittest.TestCase):
    def fixture(self, duplicate_post=False):
        blobs = {}
        archives = {}

        def shard(site, rows):
            body = HEADER + b"\n" + b"".join(
                f"{site}\t{post}\t{md5}\t{url}\t\t\t\n".encode() for post, md5, url in rows)
            payload = body + b"fixture"
            digest = sha(payload)
            name = f"v2-{site}-{digest}.7z"
            blobs["booru-cache/" + name] = payload
            archives[payload] = {
                b"pack.json": json.dumps({"format": FORMAT, "version": 2, "booru": site, "urls": [
                    {"prefix": "https://media.example.com/", "suffix": ext, "sharded": False}
                    for ext in (".JPG", ".mp4", ".gif", ".bin")
                ]}).encode(),
                b"tags.txt": b"",
                b"posts.tsv": body,
            }
            return {"file": name, "bytes": len(payload), "posts": len(rows), "sha256": digest}

        aa, bb, cc = "a" * 32, "B" * 32, "c" * 32
        red = [
            shard("red", [(1, aa, "@0"), (2, bb, "@1"), (3, "bad historical field", "")]),
            shard("red", [(1 if duplicate_post else 4, aa.upper(), "@0"), (5, "", "https://media.example.com/item.GIF?x=.mp4")]),
        ]
        blue = [shard("blue", [(1, bb.lower(), "@1"), (2, cc, "@3"), (3, "", "@0")])]
        named = [
            dict(booru="red", posts=5, files=red, labels=["preserve"]),
            dict(booru="blue", posts=3, files=blue, hashCounts={"uniqueFiles": 1, "postsWithoutMd5": 1}),
        ]
        manifest = dict(format=FORMAT, version=2, exported=42,
                        packs=[dict(booru=None, posts=8, files=red + blue), *named])
        return manifest, blobs, archives

    def run_fixture(self, *, duplicate_post=False, tampered_archive=False):
        manifest, blobs, archives = self.fixture(duplicate_post)
        if tampered_archive:
            path = next(iter(blobs))
            blobs[path] += b"x"
        raw = json.dumps(manifest).encode()

        def read(commit, path, maximum):
            self.assertNotEqual(path, MANIFEST)  # reads only pinned shard data here
            return blobs[path]

        with tempfile.TemporaryDirectory() as tmp, patch("validate_contribution.entries", archives.__getitem__):
            counts = recount("f" * 40, raw, Path(tmp), read)
        return manifest, raw, counts

    def test_exact_cross_site_union_and_historical_invalid_and_empty_md5(self):
        old, raw, plan = self.run_fixture()
        self.assertEqual(plan["sites"], {
            "red": {"uniqueFiles": 2, "postsWithoutMd5": 2},
            "blue": {"uniqueFiles": 2, "postsWithoutMd5": 1},
        })
        self.assertEqual(plan["aggregate"], {"uniqueFiles": 3, "postsWithoutMd5": 3})
        self.assertEqual(plan["mediaSites"], {
            "red": {"images": 2, "videos": 1, "gifs": 1, "unknown": 1},
            "blue": {"images": 0, "videos": 1, "gifs": 0, "unknown": 2},
        })
        self.assertEqual(plan["mediaAggregate"], {"images": 2, "videos": 2, "gifs": 1, "unknown": 3})
        updated = with_counts(raw, plan)
        self.assertFalse(stats_present(raw))  # only one site previously had partial stats
        self.assertTrue(stats_present(json.dumps(updated).encode()))
        for pack in updated["packs"]:
            pack.pop("hashCounts")
            pack.pop("mediaCounts")
        for pack in old["packs"]:
            pack.pop("hashCounts", None)
        self.assertEqual(updated, old)  # exported timestamp, archive paths and metadata stay identical

    def test_refuses_duplicate_post_ids_and_tampered_archives(self):
        with self.assertRaisesRegex(ValueError, "duplicate post ID"):
            self.run_fixture(duplicate_post=True)
        with self.assertRaisesRegex(ValueError, "published archive does not match"):
            self.run_fixture(tampered_archive=True)

    def test_refuses_stale_manifest_and_invalid_aggregate_plan(self):
        _, raw, plan = self.run_fixture()
        with self.assertRaisesRegex(ValueError, "manifest changed"):
            with_counts(raw + b" ", plan)
        plan["aggregate"]["postsWithoutMd5"] = 2
        with self.assertRaisesRegex(ValueError, "invalid aggregate"):
            with_counts(raw, plan)

    def test_refuses_inconsistent_media_totals(self):
        _, raw, plan = self.run_fixture()
        plan["mediaAggregate"] = {"images": 3, "videos": 1, "gifs": 1, "unknown": 3}
        with self.assertRaisesRegex(ValueError, "invalid media counts"):
            with_counts(raw, plan)
