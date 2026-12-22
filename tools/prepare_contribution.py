#!/usr/bin/env python3
"""Prepare a local Argonaut Cache proposal; no network or credentials."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat

FORMAT = "stashddl-booru-cache"
MAX_MANIFEST = 4 * 1024 * 1024
MAX_SHARD = 48_000_000
MAX_FILES = 120
MAX_POSTS = MAX_FILES * 500_000


def manifest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular manifest file: {path}")
    with path.open("rb") as file:
        raw = file.read(MAX_MANIFEST + 1)
    if len(raw) > MAX_MANIFEST:
        raise ValueError("Manifest is too large")
    data = json.loads(raw)
    if (not isinstance(data, dict) or data.get("format") != FORMAT
            or type(data.get("version")) is not int or data["version"] != 2
            or not isinstance(data.get("packs"), list)
            or any(not isinstance(pack, dict) for pack in data["packs"])):
        raise ValueError("Expected V2 Argonaut cache manifest")
    return raw, data


def pack_files(manifest_data, site):
    packs = [p for p in manifest_data["packs"] if p.get("booru") == site]
    if len(packs) != 1 or not isinstance(packs[0].get("files"), list) or not packs[0]["files"]:
        raise ValueError(f"Expected one nonempty {site} pack")
    pack = packs[0]
    if len(pack["files"]) > MAX_FILES or type(pack.get("posts")) is not int or not 0 < pack["posts"] <= MAX_POSTS:
        raise ValueError(f"{site} exceeds the contribution limits")
    result = {}
    for entry in pack["files"]:
        if not isinstance(entry, dict):
            raise ValueError("Invalid archive record")
        name, sha, size = (entry.get(k) for k in ("file", "sha256", "bytes"))
        if (not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha)
                or name != f"v2-{site}-{sha}.7z" or type(size) is not int
                or not 0 < size <= MAX_SHARD or name in result):
            raise ValueError("Invalid or repeated archive name, digest, or size")
        result[name] = size, sha
    return result


def copy_verified(source, target, size, expected_sha):
    if source.is_symlink() or not source.is_file():
        raise ValueError(f"Missing or non-regular archive: {source.name}")
    digest = hashlib.sha256()
    with source.open("rb") as src, target.open("xb") as dst:
        meta = os.fstat(src.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_size != size:
            raise ValueError(f"Archive size mismatch: {source.name}")
        remaining = size
        while remaining:
            chunk = src.read(min(remaining, 1024 * 1024))
            if not chunk:
                raise ValueError(f"Archive truncated: {source.name}")
            digest.update(chunk)
            dst.write(chunk)
            remaining -= len(chunk)
        if src.read(1) or digest.hexdigest() != expected_sha:
            raise ValueError(f"Archive digest mismatch: {source.name}")


def prepare(export_dir, base_manifest, site, output):
    if not re.fullmatch(r"[a-z0-9]{1,32}", site):
        raise ValueError("Invalid site key")
    raw, base = manifest(base_manifest)
    _, exported = manifest(export_dir / "manifest-v2.json")
    old = pack_files(base, site)
    new = pack_files(exported, site)
    if any(size_hash != old[name] for name, size_hash in new.items() if name in old):
        raise ValueError("Conflicting metadata for unchanged archive")
    archives = sorted(new.keys() - old.keys())
    replace = sorted(old.keys() - new.keys())
    if not archives:
        if replace:
            raise ValueError("Refusing a deletion-only contribution")
        return None

    # Create our own destination, never overwrite existing files. On error only
    # remove this newly created directory, not the export or another proposal.
    output.mkdir()
    try:
        submission = output / "submissions" / site
        submission.mkdir(parents=True)
        for name in archives:
            copy_verified(export_dir / name, submission / name, *new[name])
        proposal = dict(baseManifestSha256=hashlib.sha256(raw).hexdigest(),
                        baseSiteSha256=hashlib.sha256("\n".join(sorted(old)).encode("ascii")).hexdigest(),
                        site=site, replace=replace, archives=archives)
        (submission / "proposal.json").write_text(
            json.dumps(proposal, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyboardInterrupt):
        shutil.rmtree(output)
        raise
    return proposal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export-dir", required=True, type=Path)
    parser.add_argument("--base-manifest", required=True, type=Path,
                        help="Exact unmodified manifest bytes obtained from Argonaut-Cache before export")
    parser.add_argument("--site", required=True, help="One site key from the export manifest")
    parser.add_argument("--output", required=True, type=Path, help="New local staging directory")
    args = parser.parse_args()
    try:
        proposal = prepare(args.export_dir, args.base_manifest, args.site, args.output)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Cannot stage contribution: {error}\n")
    if proposal is None:
        print("No archive changes; nothing staged.")
    else:
        print(f"Staged {len(proposal['archives'])} archive(s), "
              f"proposing {len(proposal['replace'])} replacement(s). Nothing was uploaded.")


if __name__ == "__main__":
    main()
