import hashlib
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
from unittest.mock import patch

from profiles import (FORMAT, BOORUS, SOCIAL_TARGETS, booru_projection, compact, encode, expand,
                      merged, normalized, parse, profile, projection, require_registered, validate,
                      social_row, validate_full)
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

    def test_grouped_v2_round_trips_per_board_and_preserves_tombstones(self):
        matching = Q[:2] + ["e621", Q[3]]
        different_creator = ["fanbox", "2", "e621", Q[3]]
        same_board_different_query = Q[:3] + ["another_artist"]
        old = normalized(doc([A], booru_queries=[Q, matching, different_creator,
                                                same_board_different_query], display_names=[D, REF]))
        grouped = compact(old, include_known=False)
        self.assertEqual(grouped["version"], 2)
        self.assertNotIn("booru_queries", grouped)
        self.assertEqual(grouped["sites"], ["booru:danbooru", "booru:e621", "service:fanbox", "service:patreon"])
        self.assertIn([4, Q[1], Q[3], [1, 2]], grouped["queries"])
        self.assertIn([3, "2", "account", [4, "1"]], grouped["display_names"])
        self.assertEqual(grouped["links"], [[3, "2", 4, "1"]])
        self.assertEqual(expand(grouped), old)
        self.assertEqual(expand(compact(normalized(doc()))), normalized(doc()))
        # Blocking only Danbooru does not block the identical e621 query
        # or that query under a different creator identity.
        incoming = expand(compact(normalized(doc(booru_blacklist=[Q]))))
        blocked = merged(old, projection(old), incoming)
        self.assertNotIn(Q, blocked["booru_queries"])
        self.assertIn(matching, blocked["booru_queries"])
        self.assertIn(different_creator, blocked["booru_queries"])
        self.assertIn(same_board_different_query, blocked["booru_queries"])
        self.assertEqual(merged(blocked, projection(blocked), old), blocked)
        self.assertEqual(expand(compact(blocked)), blocked)
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "proposal.json"
            raw = encode(compact(blocked))
            file.write_bytes(raw)
            path = f"creator-links/contributions/{hashlib.sha256(raw).hexdigest()}.json"
            self.assertEqual(verify_blob(file, path), blocked)
            self.assertEqual(parse(file, version=2), blocked)
            with self.assertRaises(ValueError):
                parse(file, version=1)

    def test_registry_ids_survive_new_sites_and_unused_keys(self):
        current = normalized(doc(booru_queries=[Q]))
        initial = compact(current)
        self.assertEqual(set(initial["sites"]), {f"booru:{key}" for key in BOORUS} | {"service:patreon"})
        registry = initial["sites"] + ["service:unused"]
        # A contributor can have a different local registry, including unused
        # entries. Neither their order nor unused keys enter the shared registry.
        incoming = normalized(doc(booru_queries=[Q, R], display_names=[REF]))
        proposal_registry = ["service:ignored", "service:patreon", "booru:danbooru"]
        proposal = compact(incoming, proposal_registry)
        self.assertEqual(expand(proposal), incoming)
        with self.assertRaisesRegex(ValueError, "service:fanbox"):
            require_registered(expand(proposal), registry)
        # Registration is a separate maintainer action, not an upload.
        registry = registry + ["service:fanbox"]
        require_registered(expand(proposal), registry)
        after = merged(current, projection(current), expand(proposal))
        result = compact(after, registry, include_known=False)
        self.assertEqual(result["sites"], registry)
        self.assertNotIn("service:ignored", result["sites"])
        self.assertEqual(expand(result), after)
        self.assertEqual(result["queries"], sorted(result["queries"],
            key=lambda r: (result["sites"][r[0]-1], r[1], r[2])))
        # The original Patreon ID stays fixed even though Fanbox sorts first.
        patreon_id = registry.index("service:patreon") + 1
        self.assertIn([patreon_id, Q[1], Q[3], [registry.index("booru:danbooru") + 1]], result["queries"])
        # A registered but unused key is legal and remains in place.
        self.assertEqual(expand(compact(normalized(doc()), registry)), normalized(doc()))
        with patch("profiles.MAX_SITES", len(registry) - 1), self.assertRaises(ValueError):
            compact(after, registry)
        blocked_unknown = normalized(doc(booru_blacklist=[["service_x", "1", "e621", "unknown_artist"]]))
        with self.assertRaisesRegex(ValueError, "service:service_x"):
            require_registered(blocked_unknown, registry)

    def test_independent_registry_append_and_append_only_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            v1, v2, new, ids, prior = (root / name for name in
                                      ("v1.json", "v2.json", "new.json", "site_ids.json", "old_ids.json"))
            current = normalized(doc(booru_queries=[Q]))
            original = compact(current)
            v1.write_bytes(encode(current))
            v2.write_bytes(encode(original))
            prior.write_text(json.dumps(original["sites"]))
            cli = [sys.executable, str(Path(__file__).with_name("profiles.py")), str(v1)]
            def run(*args):
                return subprocess.run(cli + [str(arg) for arg in args], capture_output=True, text=True)
            registry = original["sites"] + ["service:zzz", "service:aaa"]
            numbered = {str(i): key for i, key in enumerate(registry, 1)}
            ids.write_text(json.dumps(numbered, indent=2) + "\n")
            # Appending manually does not require rewriting the compact feed.
            result = run("--compact-feed", v2, "--site-ids", ids, "--previous-site-ids", prior)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(v2.read_bytes()), original)
            # Next publication/re-encode includes the full authoritative list.
            result = run("--compact-feed", v2, "--site-ids", ids, "--compact-output", new)
            self.assertEqual(result.returncode, 0, result.stderr)
            registered = json.loads(new.read_bytes())
            self.assertEqual(registered["sites"], registry)
            self.assertEqual(registered["queries"], original["queries"])
            self.assertEqual(expand(registered), current)
            self.assertEqual(json.loads(ids.read_bytes()), numbered)
            # Explicit numeric keys determine IDs, not object member order.
            ids.write_text(json.dumps(dict(reversed(list(numbered.items())))))
            self.assertEqual(run("--compact-feed", v2, "--site-ids", ids).returncode, 0)
            ids.write_text(json.dumps(numbered))
            # A locally valid reordered embedded dictionary must fail authoritative
            # prefix validation even if rows decode to the same expanded data.
            new.write_bytes(encode(compact(current, list(reversed(registry)), include_known=False)))
            self.assertNotEqual(run("--compact-feed", new, "--site-ids", ids).returncode, 0)
            # Even when v2's prefix matches, an older unused registered ID may
            # not be removed or moved.
            for invalid in (registry[:-1], registry[:-2] + registry[-2:][::-1]):
                ids.write_text(json.dumps(invalid))
                previous = root / "prior_extended.json"
                previous.write_text(json.dumps(registry))
                self.assertNotEqual(run("--compact-feed", v2, "--site-ids", ids,
                                        "--previous-site-ids", previous).returncode, 0)
            for invalid in (
                {**numbered, "0": "service:z"},
                {**numbered, "01": "service:z"},
                {**numbered, "+1": "service:z"},
                {key: value for key, value in numbered.items() if key != "2"},
                {**numbered, "2": True},
            ):
                ids.write_text(json.dumps(invalid))
                self.assertNotEqual(run("--compact-feed", v2, "--site-ids", ids).returncode, 0)
            ids.write_text(json.dumps(numbered)[:-1] + ', "1": "service:z"}')
            self.assertNotEqual(run("--compact-feed", v2, "--site-ids", ids).returncode, 0)
            for key in ("service:patreon", "booru:missing", "social:unknown", "service:bad service"):
                ids.write_text(json.dumps(registry + [key]))
                self.assertNotEqual(run("--compact-feed", v2, "--site-ids", ids).returncode, 0)

    def test_v3_social_mappings_and_tombstones_survive_legacy_proposals(self):
        base = normalized(doc([A], booru_queries=[Q], display_names=[D]))
        x = ["patreon", "1", "social:x", "example"]
        insta = ["patreon", "1", "social:instagram", "example"]
        blocked = ["patreon", "1", "social:pixiv", "12345"]
        full = validate_full({**base, "social_queries": sorted([x, insta]), "social_blacklist": [blocked]})
        grouped = compact(full, version=3)
        self.assertEqual(expand(grouped), full)
        self.assertEqual(expand(compact(full, grouped["sites"])), base)
        self.assertEqual(booru_projection(full), base)
        self.assertEqual(merged(full, projection(base), base), full)
        # Old v1/v2 submissions are additions, not deletions of social data.
        self.assertEqual(merged(full, projection(base), expand(compact(base))), full)
        incoming = validate_full({**normalized(doc()), "social_queries": [blocked], "social_blacklist": [x]})
        result = merged(full, projection(base), incoming)
        self.assertEqual(result["social_queries"], [insta])
        self.assertEqual(result["social_blacklist"], sorted([x, blocked]))
        self.assertEqual(merged(result, projection(base), full), result)
        with self.assertRaisesRegex(ValueError, "social:instagram"):
            require_registered(full, [key for key in grouped["sites"] if key != "social:instagram"])
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "proposal.json"
            raw = encode(grouped)
            file.write_bytes(raw)
            path = f"creator-links/contributions/{hashlib.sha256(raw).hexdigest()}.json"
            self.assertEqual(verify_blob(file, path), full)
            self.assertEqual(parse(file, version=3), full)
            # A v2 document may keep social keys in its registry, but cannot
            # reference any of those targets in a query.
            file.write_bytes(encode({**grouped, "version": 2}))
            with self.assertRaises(ValueError):
                parse(file)

    def test_v3_site_specific_social_identifier_validation(self):
        valid = {"social:x": "user_1", "social:bluesky": "artist.bsky.social",
                 "social:instagram": "artist_1.name", "social:deviantart": "artist-1",
                 "social:pixiv": "1234567890"}
        self.assertEqual(set(valid), SOCIAL_TARGETS)
        for target, value in valid.items():
            row = ["patreon", "1", target, value]
            self.assertEqual(list(social_row(row)), row)
            base = normalized(doc())
            full = validate_full({**base, "social_queries":[row], "social_blacklist":[]})
            grouped = compact(full, version=3)
            self.assertEqual(expand(grouped), full)
            modified = {**grouped, "queries": [[*grouped["queries"][0][:2], value.upper(), grouped["queries"][0][3]]]}
            if value != value.upper():
                with self.assertRaises(ValueError):
                    expand(modified)
        bad = {
            "social:x": ["@artist", "a-b", "a"*16],
            "social:bluesky": ["artist", "https://artist.bsky.social", "user@bsky.social", "1.2.3.4", "example-.org", "a..b", "a.b-"],
            "social:instagram": [".artist", "artist.", "a..b", "a-b", "x"*31],
            "social:deviantart": ["-artist", "artist-", "a_b", "x"*21],
            "social:pixiv": ["0", "001", "-1", "foo", "x"*21],
        }
        for target, values in bad.items():
            for value in values + ["https://example.org/a", "a token=secret", "a@b.com/path", "a\n", "ø"]:
                with self.subTest(target=target, value=value), self.assertRaises(ValueError):
                    social_row(["patreon", "1", target, value])

    def test_grouped_v2_rejects_noncanonical_rows_targets_and_expansion(self):
        matching = Q[:2] + ["e621", Q[3]]
        grouped = compact(normalized(doc(booru_queries=[Q, matching])), include_known=False)
        row = grouped["queries"][0]
        invalid_rows = [
            row[:3] + [[]],
            row[:3] + [[1, 1]],
            row[:3] + [[2, 1]],
            row[:3] + [["booru:danbooru"]],
            row[:3] + [[3]],  # service index, not a target
            row[:3] + [[0]],
            row[:3] + [[4]],
            row[:3] + [[True]],
            row[:3] + [[1.0]],
            row[:3] + [[{"private": "value"}]],
            row[:3] + [1],
            row[:2] + ["  " + Q[3], row[3]],
            row[:2] + ["https://private.example", row[3]],
            [1, *row[1:]],  # Booru anchor
            [True, *row[1:]],
            [0, *row[1:]],
        ]
        for invalid in invalid_rows:
            with self.subTest(row=invalid), self.assertRaises(ValueError):
                expand({**grouped, "queries": [invalid]})
        for invalid in (
            {**grouped, "queries": [row[:3] + [[1]], row[:3] + [[2]]]},
            {**grouped, "queries": [row, row]},
            {**grouped, "query_blacklist": [row]},
            {**grouped, "booru_queries": []},
            {**grouped, "version": True},
            {**grouped, "version": 2.0},
            {**grouped, "sites": ["booru:danbooru", "booru:other", "service:patreon"]},
            {**grouped, "sites": ["booru:danbooru", "social:x", "service:patreon"]},
            {**grouped, "sites": ["booru:danbooru", "booru:e621", "service:bad service"]},
            {**grouped, "sites": grouped["sites"] + ["service:patreon"]},
            {**grouped, "sites": grouped["sites"] + [{}]},
            {**grouped, "links": [[1, "1", 3, "2"]]},
            {**grouped, "links": [[3, "1", 3, 2]]},
            {**grouped, "display_names": [[3, "1", "account", "patreon:1"]]},
            {**grouped, "display_names": [[3, "1", "account", [1, "2"]]]},
            {**grouped, "display_names": [[3, "1", "account", [3, 2]]]},
        ):
            with self.subTest(doc=invalid), self.assertRaises(ValueError):
                expand(invalid)
        with patch("profiles.MAX_EDGES", 2), self.assertRaises(ValueError):
            # One grouped row can reference more targets than the max expanded
            # budget after accounting for other data.
            expand({**grouped, "display_names": [[3, "1", "text", "Artist"]]})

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
