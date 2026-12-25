#!/usr/bin/env python3
"""Stage a previously validated and reviewer-approved contribution for a fast-forward commit."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from validate_contribution import MAX_FILE, MEDIA_KEYS, archive_name, read_blob, require, sha, valid_media_counts


def candidate_manifest(manifest, plan, published_at):
    site, removed, added = plan["site"], set(plan["replace"]), plan["archives"]
    packs = manifest["packs"]
    named = [pack.copy() for pack in packs if pack["booru"] is not None]
    site_pack, = [pack for pack in named if pack["booru"] == site]
    old_files = [f for f in site_pack["files"] if f["file"] not in removed]
    site_pack.update(files=old_files + added, posts=plan["candidatePosts"], tags=plan["candidateTags"])
    require(sum(f["posts"] for f in site_pack["files"]) == site_pack["posts"],
            "validated plan and manifest disagree on post total")
    # The validator counted the exact candidate records, including unknown
    # media when the original extension was not retained. Cross-site MD5
    # counts are not the sum of per-site distinct counts.
    counts = plan["candidateHashCounts"]
    require(set(counts) == {"uniqueFiles", "postsWithoutMd5"} and
            all(type(value) is int and value >= 0 for value in counts.values()) and
            sum(counts.values()) <= site_pack["posts"] and
            bool(counts["uniqueFiles"]) == (counts["postsWithoutMd5"] < site_pack["posts"]),
            "invalid validated MD5 counts")
    site_pack["hashCounts"] = counts.copy()
    media = plan["candidateMediaCounts"]
    require(valid_media_counts(media, site_pack["posts"]), "invalid validated media counts")
    site_pack["mediaCounts"] = media.copy()
    aggregate, = [pack.copy() for pack in packs if pack["booru"] is None]
    aggregate.update(posts=sum(pack["posts"] for pack in named),
                     tags=sum(pack["tags"] for pack in named),
                     files=[f for pack in named for f in pack["files"]])
    aggregate.pop("hashCounts", None)
    if all(valid_media_counts(pack.get("mediaCounts"), pack["posts"]) for pack in named):
        aggregate["mediaCounts"] = {key: sum(pack["mediaCounts"][key] for pack in named) for key in MEDIA_KEYS}
    else:
        aggregate.pop("mediaCounts", None)
    return dict(manifest, exported=max(published_at, manifest["exported"] + 1),
                packs=[aggregate, *named])


def local_commit(ref):
    return subprocess.check_output(["git", "rev-parse", ref], text=True).strip()


def stage(plan, cache_dir, read=read_blob, now=time.time):
    raw = (cache_dir / "manifest-v2.json").read_bytes()
    require(sha(raw) == plan["baseManifestSha256"], "published manifest changed; validate again")
    candidate = candidate_manifest(json.loads(raw), plan, int(now()))
    created = []
    for f in plan["archives"]:
        name = f["file"]
        require(archive_name(plan["site"], name) == f["sha256"], "invalid validated archive name")
        payload = read(plan["head"], f"submissions/{plan['site']}/{name}", MAX_FILE)
        require(len(payload) == f["bytes"] and sha(payload) == f["sha256"],
                "validated proposal bytes no longer match")
        path = cache_dir / name
        # Do not overwrite any archive, including ones kept for older clients.
        if path.exists():
            require(path.is_file() and not path.is_symlink() and path.read_bytes() == payload,
                    "existing immutable archive does not match")
        else:
            with path.open("xb") as out:
                out.write(payload)
            created.append(str(path))
    manifest = cache_dir / "manifest-v2.json"
    manifest.write_text(json.dumps(candidate, indent=2) + "\n", encoding="utf-8")
    return [*created, str(manifest)]


def main():
    plan = json.loads(os.environ["VALIDATED_PLAN"])
    require(local_commit("HEAD") == plan["base"] and local_commit("FETCH_HEAD") == plan["head"],
            "checked-out base or fetched proposal changed; validate again")
    require(os.environ["APPROVED_HEAD"] == plan["head"], "approved head differs from validated head")
    paths = stage(plan, Path("booru-cache"))
    subprocess.run(["git", "add", "--", *paths], check=True)
    subprocess.run(["git", "-c", "user.name=github-actions[bot]", "-c",
                    "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                    "commit", "-m", f"Publish validated {plan['site']} cache contribution (#2)"],
                   check=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError, subprocess.CalledProcessError):
        print("Publication preparation failed; no remote changes were made.", file=sys.stderr)
        sys.exit(1)
