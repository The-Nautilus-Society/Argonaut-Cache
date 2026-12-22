"""Bound PR scope using GitHub's metadata before fetching candidate blobs."""

import argparse
import json
import re
import sys

from validate_contribution import MAX_FILES, SITE, archive_name, require
from select_cache_proposal import automatic_site, approved_writer_ids


def check_head(pr, head):
    require(pr["state"] == "open" and pr["base"]["ref"] == "main"
            and pr["head"]["sha"] == head, "PR is not open on main at the requested head")
    require(2 <= pr["changed_files"] <= MAX_FILES + 1, "invalid number of changed files")


def authorize_publish(pr, repo_id, site, actor_id, collaborators):
    # The owner may manually authorize any valid proposal. A workflow-triggered
    # publish is allowed only for an approved writer's own repository draft.
    if actor_id == 8496821:
        return
    require(actor_id == 41898282, "manual publication requires the repository owner")
    require(automatic_site(pr, repo_id) == site, "automatic publication requires an eligible draft")
    require((pr.get("user") or {}).get("id") in approved_writer_ids(collaborators),
            "automatic publication requires current repository write access")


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
    mode.add_argument("--authorize-publish", metavar="SITE")
    cli.add_argument("--repo-id", type=int)
    cli.add_argument("--actor-id", type=int)
    cli.add_argument("--collaborators")
    args = cli.parse_args()
    try:
        payload = json.load(sys.stdin)
        if args.authorize_publish:
            with open(args.collaborators) as f:
                authorize_publish(payload, args.repo_id, args.authorize_publish, args.actor_id, json.load(f))
        elif args.head:
            check_head(payload, args.head)
        else:
            check_paths(payload, args.site)
    except (ValueError, TypeError, KeyError) as exc:
        sys.exit(f"Invalid submission: {exc}")


if __name__ == "__main__":
    main()
