"""Offline shell integration using pinned synthetic Git objects and mocked PR metadata."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from profiles import encode, normalized, projection, parse
from test_profiles import A, B, Q, D, doc


@unittest.skipUnless(shutil.which("git") and shutil.which("jq") and shutil.which("bash"), "needs git, jq and bash")
class PrepareTest(unittest.TestCase):
    def test_exact_head_is_data_only_and_changed_head_rejected(self):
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
            (cache / "linked_accounts.json").write_bytes(encode(projection(current)))
            git("add", ".")
            git("commit", "-m", "trusted base")
            base = git("rev-parse", "HEAD")
            changed_name = D[:3] + ["Corrected Name"]
            raw = encode(normalized(doc([B], [A], display_names=[changed_name])))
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
            env["AUTO_PROFILE"] = "publish"
            result=run()
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            self.assertEqual(parse(runner / "creator-profile-published.json"), normalized(doc([B], [A], [Q], display_names=[changed_name])))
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
            # Metadata still describes the reviewed head, but its ref changed.
            git("update-ref", "refs/pull/7/head", base)
            self.assertNotEqual(run().returncode, 0)


if __name__ == "__main__":
    unittest.main()
