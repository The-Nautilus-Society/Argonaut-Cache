import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from profiles import FORMAT, BOORUS, encode, merged, normalized, parse, profile, projection, validate
from profile_proposal import proposal_path, verify_blob

A = ["patreon", "1", "fanbox", "2"]
B = ["gumroad", "3", "fanbox", "2"]
Q = ["patreon", "1", "danbooru", "example_artist_(illustrator)"]
R = ["fanbox", "2", "e621", "artist:example"]
D = ["patreon", "1", "text", "Example Artist"]
REF = ["fanbox", "2", "account", "patreon:1"]


def doc(links=(), blacklist=(), booru_queries=(), booru_blacklist=(), display_names=()):
    return {
        "format": FORMAT, "version": 1, "links": list(links), "blacklist": list(blacklist),
        "booru_queries": list(booru_queries), "booru_blacklist": list(booru_blacklist),
        "display_names": list(display_names),
    }


class Tests(unittest.TestCase):
    def test_stale_proposals_union_and_never_resurrect_blocked_rows(self):
        old = normalized(doc([A], booru_queries=[Q], display_names=[D]))
        legacy = projection(normalized(doc([B], [A])))
        stale = normalized(doc([A], booru_queries=[Q, R], display_names=[REF]))
        # Concurrent/v1 additions and blacklists made since stale local sync survive.
        new = merged(old, legacy, stale)
        self.assertEqual(new, normalized(doc([B], [A], [Q, R], display_names=[D, REF])))
        erase_query = normalized(doc(booru_blacklist=[Q]))
        blocked = merged(new, projection(new), erase_query)
        self.assertEqual(blocked["booru_queries"], [R])
        self.assertEqual(merged(blocked, projection(blocked), stale), blocked)
        self.assertEqual(profile(projection(blocked))["blacklist"], blocked["blacklist"])

    def test_query_normalization_and_invalid_content(self):
        spaced = Q[:3] + ["  example_artist    -(series) "]
        plain = Q[:3] + ["example_artist -(series)"]
        self.assertEqual(normalized(doc(booru_queries=[spaced], booru_blacklist=[plain])),
                         normalized(doc(booru_blacklist=[plain])))
        for invalid in (Q[:2] + ["unknown-booru", "artist"], Q[:3] + ["   "],
                        Q[:3] + ["http://private.example"], Q[:3] + ["x token=SECRET"],
                        Q[:3] + ["x\nfoo"], Q[:3] + ["x"*513], Q[:3] + [4]):
            with self.subTest(row=invalid), self.assertRaises(ValueError):
                normalized(doc(booru_queries=[invalid]))
        with self.assertRaises(ValueError):
            validate(doc(booru_queries=[spaced]))
        self.assertIn("rule34hentai", BOORUS)
        self.assertIn("idolcomplex", BOORUS)

    def test_reviewed_name_preferences_and_no_implicit_override(self):
        old = normalized(doc(display_names=[D]))
        conflict = D[:3] + ["Alternative"]
        new = normalized(doc(display_names=[conflict]))
        self.assertEqual(merged(old, projection(old), new), old)
        self.assertEqual(merged(old, projection(old), new, True), new)
        with self.assertRaisesRegex(ValueError, "Published display names changed"):
            merged(old, projection(old), new, reject_name_conflicts=True)
        self.assertEqual(merged(old, projection(old), old, reject_name_conflicts=True), old)
        with self.assertRaises(ValueError):
            normalized(doc(display_names=[D, conflict]))
        for invalid in (D[:2]+["private","name"], D[:3]+["https://x.test"],
                        D[:3]+["x"*257], D[:2]+["account","patreon:"],
                        D[:2]+["account","patreon:https://private.test"]):
            with self.subTest(row=invalid), self.assertRaises(ValueError):
                normalized(doc(display_names=[invalid]))
        # Account references use stable identity, even if its relation is
        # severed later. Client will display the safe anchor fallback.
        self.assertEqual(normalized(doc([A], [A], display_names=[REF]))["display_names"], [REF])

    def test_shape_and_duplicate_json_keys_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            invalid = doc()
            invalid["download_history"] = ["sensitive"]
            path.write_bytes(encode(invalid))
            with self.assertRaises(ValueError):
                parse(path)
            path.write_text('{"format":"argonaut-creator-profiles","version":1,"version":1,'
                            '"links":[],"blacklist":[],"booru_queries":[],"booru_blacklist":[]}')
            with self.assertRaises(ValueError):
                parse(path)
            old_format = doc()
            del old_format["display_names"]
            path.write_bytes(encode(old_format))
            self.assertEqual(parse(path), doc())
            path.write_bytes(encode(doc([A], [A])))
            with self.assertRaises(ValueError):
                parse(path)

    def test_digest_and_exact_pr_scope(self):
        raw = encode(normalized(doc([A], booru_queries=[Q])))
        digest = hashlib.sha256(raw).hexdigest()
        sha = "a"*40
        path = f"creator-links/contributions/{digest}.json"
        pr = {"state":"open", "base":{"ref":"main","repo":{"id":1}}, "changed_files":1,
              "head":{"ref":f"creator-links/contribution-{digest}", "sha":sha}}
        compare = {"files":[{"filename":path,"status":"added"}]}
        self.assertEqual(proposal_path(pr, compare, sha, 1), path)
        pr.update(draft=True, user={"id":8496821})
        pr["head"]["repo"] = {"id":1}
        self.assertEqual(proposal_path(pr, compare, sha, 1, "publish"), path)
        pr["user"]["id"] = 123
        self.assertEqual(proposal_path(pr, compare, sha, 1, "validate"), path)
        with self.assertRaises(ValueError):
            proposal_path(pr, compare, sha, 1, "publish")
        self.assertEqual(proposal_path(pr, compare, sha, 1, "publish", 123), path)
        with self.assertRaises(ValueError):
            proposal_path(pr, compare, sha, 1, "publish", 456)
        pr["head"]["repo"]["id"] = 2
        with self.assertRaises(ValueError):
            proposal_path(pr, compare, sha, 1, "validate")
        for changed in [
            {"files":compare["files"] + [{"filename":".github/workflows/evil.yml","status":"modified"}]},
            {"files":[{"filename":path,"status":"modified"}]},
            {"files":[{"filename":"creator-links/creator_profiles.json","status":"added"}]},
        ]:
            with self.assertRaises(ValueError):
                proposal_path(pr, changed, sha, 1)
        with self.assertRaises(ValueError):
            proposal_path(pr, compare, "b"*40, 1)
        with self.assertRaises(ValueError):
            proposal_path(pr, compare, sha, 3)
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "data"
            file.write_bytes(raw)
            self.assertEqual(verify_blob(file, path), normalized(doc([A], booru_queries=[Q])))
            file.write_bytes(raw + b" ")
            with self.assertRaises(ValueError):
                verify_blob(file, path)


if __name__ == "__main__":
    unittest.main()
