"""Offline shell integration using pinned synthetic Git objects and mocked PR metadata."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from profiles import compact, encode, normalized, projection, parse
from test_profiles import A, B, Q, D, doc


@unittest.skipUnless(shutil.which("git") and shutil.which("jq") and shutil.which("bash"), "needs git, jq and bash")
class PrepareTest(unittest.TestCase):
    def test_exact_head_is_data_only_and_changed_head_rejected(self):
        for version in (1, 2):
            with self.subTest(version=version):
                self._check_proposal(version)

    def _check_proposal(self, version):
        scripts = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            remote, local, runner, bin_dir = [root / p for p in ("remote", "work", "runner", "bin")]
            runner.mkdir()
            bin_dir.mkdir()

            def git(*args, cwd=remote):
                return subprocess.run(["git", *args], cwd=cwd, text=True, check=True,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.strip()

            remote.mkdir()
            git("init", "-b", "main")
            git("config", "user.name", "fixture")
            git("config", "user.email", "fixture@example.invalid")
            cache = remote / "creator-links"
            cache.mkdir()
            for name in ("validate.py", "profiles.py", "profile_proposal.py", "prepare-proposal.sh"):
                shutil.copy(scripts / name, cache / name)
            current = normalized(doc([A], booru_queries=[Q], display_names=[D]))
            (cache / "creator_profiles.json").write_bytes(encode(current))
            registry = compact(current)["sites"] + ["service:historic", "service:gumroad"]
            # A maintainer appended Gumroad to the independent registry but
            # the existing compact feed still embeds an older ID prefix.
            (cache / "creator_profiles_v2.json").write_bytes(encode(compact(current, registry[:-1], include_known=False)))
            (cache / "site_ids.json").write_text(json.dumps(registry, indent=2) + "\n")
            (cache / "linked_accounts.json").write_bytes(encode(projection(current)))
            git("add", ".")
            git("commit", "-m", "trusted base")
            base = git("rev-parse", "HEAD")
            changed_name = D[:3] + ["Corrected Name"]
            proposal = normalized(doc([B], [A], display_names=[changed_name]))
            if version == 2:
                proposal = compact(proposal, ["service:not_registered", "service:gumroad"])
            raw = encode(proposal)
            digest = hashlib.sha256(raw).hexdigest()
            branch = f"creator-links/contribution-{digest}"
            path = f"creator-links/contributions/{digest}.json"
            git("checkout", "-b", branch)
            file = remote / path
            file.parent.mkdir()
            file.write_bytes(raw)
            git("add", path)
            git("commit", "-m", "contribution")
            expected = git("rev-parse", "HEAD")
            git("update-ref", "refs/pull/7/head", expected)
            git("checkout", "main")
            git("clone", str(remote), str(local), cwd=root)
            pr = {"state": "open", "base": {"ref": "main", "repo": {"id": 1}},
                  "changed_files": 1, "draft": True, "user": {"id": 8496821},
                  "head": {"sha": expected, "ref": branch, "repo": {"id":1}}}
            (root / "pr.json").write_text(json.dumps(pr))
            (root / "compare.json").write_text(json.dumps({"files":[{"filename":path,"status":"added"}]}))
            gh = bin_dir / "gh"
            gh.write_text('#!/bin/sh\ncase "$2" in\n */pulls/7) cat "$FIXTURE/pr.json";;\n */compare/*) cat "$FIXTURE/compare.json";;\n */collaborators/*/permission) cat "$FIXTURE/permission.json";;\n *) exit 1;;\nesac\n')
            gh.chmod(0o755)
            env = {**os.environ, "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
                   "FIXTURE": str(root), "RUNNER_TEMP": str(runner),
                   "GITHUB_REPOSITORY": "fixture/cache", "GITHUB_REPOSITORY_ID": "1",
                   "PYTHONDONTWRITEBYTECODE": "1"}
            run = lambda: subprocess.run(["bash","creator-links/prepare-proposal.sh","7",expected],
                                         cwd=local, env=env, text=True, capture_output=True)
            result = run()
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            published = parse(runner / "creator-profile-published.json")
            self.assertEqual(published, normalized(doc([B], [A], [Q], display_names=[D])))
            self.assertEqual(parse(runner / "creator-profile-v2.json", version=2), published)
            self.assertEqual(json.loads((runner / "creator-profile-v2.json").read_text())["sites"],
                             registry)
            self.assertEqual(json.loads((local / "creator-links/site_ids.json").read_text()), registry)
            env["AUTO_PROFILE"] = "publish"
            result=run()
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            self.assertEqual(parse(runner / "creator-profile-published.json"), normalized(doc([B], [A], [Q], display_names=[changed_name])))
            self.assertEqual(parse(runner / "creator-profile-v2.json", version=2), parse(runner / "creator-profile-published.json"))
            self.assertEqual(json.loads((runner / "creator-profile-legacy.json").read_text()), projection(published))
            pr["user"] = {"id":123,"login":"fixture-writer"}
            (root / "pr.json").write_text(json.dumps(pr))
            self.assertNotEqual(run().returncode, 0)
            (root / "permission.json").write_text(json.dumps({"user":{"id":123},"permission":"read"}))
            self.assertNotEqual(run().returncode, 0)
            (root / "permission.json").write_text(json.dumps({"user":{"id":456},"permission":"write"}))
            self.assertNotEqual(run().returncode, 0)
            (root / "permission.json").write_text(json.dumps({"user":{"id":123},"permission":"write"}))
            self.assertEqual(run().returncode, 0)
            env["AUTO_PROFILE"] = "validate"
            self.assertEqual(run().returncode, 0)
            self.assertEqual(git("rev-parse", "HEAD", cwd=local), base)
            self.assertEqual(git("status", "--porcelain", cwd=local), "")
            self.assertFalse((local / path).exists())
            # Trusted published formats must agree, otherwise fail without output.
            local_v2 = local / "creator-links/creator_profiles_v2.json"
            original = local_v2.read_bytes()
            # Same valid published rows, but Gumroad lacks a registered ID.
            local_ids = local / "creator-links/site_ids.json"
            original_ids = local_ids.read_bytes()
            local_ids.write_text(json.dumps(registry[:-1]))
            rejected = run()
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Unregistered creator-profile site keys", rejected.stderr)
            local_ids.write_bytes(original_ids)
            # Numeric ID mismatch, even with semantically identical v2 rows.
            local_v2.write_bytes(encode(compact(current, list(reversed(registry)), include_known=False)))
            self.assertNotEqual(run().returncode, 0)
            local_v2.write_bytes(encode(compact(normalized(doc()))))
            self.assertNotEqual(run().returncode, 0)
            local_v2.write_bytes(original)
            # Metadata still describes the reviewed head, but its ref changed.
            git("update-ref", "refs/pull/7/head", base)
            self.assertNotEqual(run().returncode, 0)


if __name__ == "__main__":
    unittest.main()
