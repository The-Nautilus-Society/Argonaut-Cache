"""Bound an exact creator-profile PR to a single digest-named data blob."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

from profiles import MAX_BYTES, parse

PREFIX = "creator-links/contributions/"
BRANCH = re.compile(r"creator-links/contribution-([0-9a-f]{64})")
SHA = re.compile(r"[0-9a-f]{40}")
OWNER_ID = 8496821


def proposal_path(pr, comparison, expected, repo_id, automatic=None, approved_writer_id=None):
    head = pr.get("head") or {}
    match = BRANCH.fullmatch(head.get("ref", ""))
    if (not match or not SHA.fullmatch(expected) or pr.get("state") != "open"
            or (pr.get("base") or {}).get("ref") != "main"
            or ((pr.get("base") or {}).get("repo") or {}).get("id") != repo_id
            or head.get("sha") != expected or pr.get("changed_files") != 1):
        raise ValueError("Not an open, exact-head creator profile proposal for this repository")
    if automatic and (pr.get("draft") is not True
            or (head.get("repo") or {}).get("id") != repo_id
            or (automatic == "publish" and (pr.get("user") or {}).get("id") != OWNER_ID
                and (approved_writer_id is None or (pr.get("user") or {}).get("id") != approved_writer_id))):
        raise ValueError("Automatic publication requires a currently approved cache writer’s own same-repository draft")
    path = PREFIX + match[1] + ".json"
    files = comparison.get("files")
    if (not isinstance(files, list) or len(files) != 1
            or files[0].get("filename") != path or files[0].get("status") != "added"):
        raise ValueError("Creator profile proposal may only add its one digest-named JSON")
    return path


def verify_blob(path, expected_path):
    match = re.fullmatch(PREFIX + r"([0-9a-f]{64})\.json", expected_path)
    if not match:
        raise ValueError("Invalid contribution path")
    with path.open("rb") as f:
        data = f.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != match[1]:
        raise ValueError("Oversized contribution or SHA-256 does not match its filename")
    return parse(path)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_mutually_exclusive_group(required=True)
    modes.add_argument("--metadata", nargs=4, metavar=("PR_JSON", "COMPARE_JSON", "SHA", "REPO_ID"))
    modes.add_argument("--blob", nargs=2, metavar=("LOCAL_JSON", "EXPECTED_PATH"))
    cli.add_argument("--automatic", choices=("validate", "publish"))
    cli.add_argument("--approved-writer-id", type=int)
    args = cli.parse_args()
    if args.metadata:
        pr, compare, sha, repo_id = args.metadata
        print(proposal_path(json.loads(Path(pr).read_text()), json.loads(Path(compare).read_text()), sha, int(repo_id), args.automatic, args.approved_writer_id))
    else:
        path, name = args.blob
        verify_blob(Path(path), name)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        sys.exit(str(exc))
