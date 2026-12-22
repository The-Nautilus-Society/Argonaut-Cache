"""Bound PR scope using GitHub's metadata before fetching candidate blobs."""

import argparse
import json
import re
import sys

from validate_contribution import MAX_FILES, SITE, archive_name, require


def check_head(pr, head):
    require(pr["state"] == "open" and pr["base"]["ref"] == "main"
            and pr["head"]["sha"] == head, "PR is not open on main at the requested head")
    require(2 <= pr["changed_files"] <= MAX_FILES + 1, "invalid number of changed files")


def check_paths(pages, site):
    require(SITE.fullmatch(site), "expected a named site")
    files = [item for page in pages for item in page]
    require(2 <= len(files) <= MAX_FILES + 1, "invalid number of changed files")
    prefix = f"submissions/{site}/"
    names = set()
    for item in files:
        name = item["filename"]
        require(item["status"] == "added" and name.startswith(prefix),
                "PR must only add files in the specified site's submissions folder")
        name = name[len(prefix):]
        require(name not in names, "duplicate submission path")
        if name != "proposal.json":
            archive_name(site, name)
        names.add(name)
    require("proposal.json" in names, "missing proposal.json")


def main():
    cli = argparse.ArgumentParser()
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--head")
    mode.add_argument("--site")
    args = cli.parse_args()
    try:
        payload = json.load(sys.stdin)
        check_head(payload, args.head) if args.head else check_paths(payload, args.site)
    except (ValueError, TypeError, KeyError) as exc:
        sys.exit(f"Invalid submission: {exc}")


if __name__ == "__main__":
    main()
