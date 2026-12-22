import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from prepare_contribution import FORMAT, MAX_SHARD, prepare


def entry(blob, site="example"):
    sha = hashlib.sha256(blob).hexdigest()
    return {"file": f"v2-{site}-{sha}.7z", "sha256": sha, "bytes": len(blob)}


class PrepareTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base, self.export, self.output = self.root / "base.json", self.root / "export", self.root / "out"
        self.export.mkdir()
        self.old = entry(b"replaced")
        self.same = entry(b"unchanged")
        self.new = entry(b"new verified compressed bytes")
        self.manifest(self.base, [self.old, self.same])
        self.manifest(self.export / "manifest-v2.json", [self.same, self.new])
        (self.export / self.new["file"]).write_bytes(b"new verified compressed bytes")

    def manifest(self, path, files):
        path.write_text(json.dumps({"format": FORMAT, "version": 2,
            "packs": [{"booru": "example", "files": files, "posts": len(files)},
                      {"booru": "different", "files": [entry(b"irrelevant", "different")]}]},
            indent=4) + "\n", encoding="utf-8")

    def stage(self):
        return prepare(self.export, self.base, "example", self.output)

    def assertRejected(self, message):
        with self.assertRaisesRegex(ValueError, message):
            self.stage()
        self.assertFalse(self.output.exists())

    def test_replaces_one_and_does_not_copy_unchanged(self):
        proposal = self.stage()
        folder = self.output / "submissions" / "example"
        self.assertEqual(proposal, {"baseManifestSha256": hashlib.sha256(self.base.read_bytes()).hexdigest(),
            "baseSiteSha256": hashlib.sha256("\n".join(sorted([self.old["file"], self.same["file"]])).encode("ascii")).hexdigest(),
            "site": "example", "archives": [self.new["file"]], "replace": [self.old["file"]]})
        self.assertEqual({p.name for p in folder.iterdir()}, {"proposal.json", self.new["file"]})
        self.assertEqual(json.loads((folder / "proposal.json").read_text()), proposal)
        self.assertEqual((folder / self.new["file"]).read_bytes(), (self.export / self.new["file"]).read_bytes())

    def test_add_only(self):
        self.manifest(self.base, [self.same])
        self.assertEqual(self.stage()["replace"], [])

    def test_no_change(self):
        self.manifest(self.export / "manifest-v2.json", [self.old, self.same])
        self.assertIsNone(self.stage())
        self.assertFalse(self.output.exists())

    def test_deletion_only(self):
        self.manifest(self.export / "manifest-v2.json", [self.same])
        self.assertRejected("deletion-only")

    def test_bad_size_and_digest_leave_no_bundle(self):
        shard = self.export / self.new["file"]
        shard.write_bytes(b"x")
        self.assertRejected("size mismatch")
        shard.write_bytes(b"x" * self.new["bytes"])
        self.assertRejected("digest mismatch")

    def test_wrong_board_path_duplicate_and_size(self):
        for bad in [entry(b"x", "different"), dict(self.new, file="../outside.7z"),
                    dict(self.new, bytes=MAX_SHARD+1), dict(self.same)]:
            self.manifest(self.export / "manifest-v2.json", [self.same, bad])
            self.assertRejected("Invalid or repeated")

    def test_site_must_already_exist(self):
        self.manifest(self.base, [self.old])
        with self.assertRaisesRegex(ValueError, "Expected one nonempty absent pack"):
            prepare(self.export, self.base, "absent", self.output)
        self.assertFalse(self.output.exists())

    def test_existing_destination_is_preserved(self):
        self.output.mkdir()
        marker = self.output / "keep"
        marker.write_text("untouched")
        with self.assertRaises(FileExistsError):
            self.stage()
        self.assertEqual(marker.read_text(), "untouched")

    def test_missing_archive(self):
        (self.export / self.new["file"]).unlink()
        self.assertRejected("Missing or non-regular")

    def test_symlink_is_not_copied(self):
        source = self.export / self.new["file"]
        source.rename(self.root / "linked")
        try:
            source.symlink_to(self.root / "linked")
        except (NotImplementedError, OSError):
            self.skipTest("symlinks unavailable")
        self.assertRejected("Missing or non-regular")


if __name__ == "__main__":
    unittest.main()
