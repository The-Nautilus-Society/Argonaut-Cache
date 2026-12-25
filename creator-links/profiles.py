#!/usr/bin/env python3
"""Validate/merge public creator profiles, with the link-only v1 projection."""

import argparse
import json
from pathlib import Path
import sys
import unicodedata

from validate import (
    FORMAT as LEGACY_FORMAT, MAX_BYTES, MAX_EDGES, canonical,
    parse as parse_legacy, unique_object, valid_key, validate as validate_legacy,
)

FORMAT = "argonaut-creator-profiles"
BOORUS = frozenset("""
danbooru safebooru bleachbooru atfbooru gelbooru rule34 safebooruorg e621 e926
yandere konachan tbib xbooru sakugabooru rule34hentai paheal rule34us rule34xyz
sankaku idolcomplex
""".split())
FIELDS = ("links", "blacklist", "booru_queries", "booru_blacklist", "display_names")
SECRET_MARKERS = (
    "://", "www.", "api_key=", "apikey=", "access_token=", "token=",
    "password=", "authorization=",
)


def plain_text(value, limit):
    if not isinstance(value, str) or any(unicodedata.category(c) == "Cc" for c in value):
        raise ValueError("Creator profile text has invalid type or controls")
    value = " ".join(value.split())
    if (not value or len(value.encode("utf-8")) > limit
            or any(marker in value.lower() for marker in SECRET_MARKERS)):
        raise ValueError("Creator profile text is empty, oversized or URL/credential-like")
    return value


def booru_row(row):
    if not isinstance(row, list) or len(row) != 4:
        raise ValueError("Expected a four-field Booru query row")
    service, creator_id, booru, query = row
    if not valid_key(service, creator_id) or not isinstance(booru, str) or booru not in BOORUS:
        raise ValueError("Invalid creator or built-in Booru key")
    return service, creator_id, booru, plain_text(query, 512)


def name_row(row):
    if not isinstance(row, list) or len(row) != 4:
        raise ValueError("Expected a four-field display-name row")
    service, creator_id, mode, value = row
    if not valid_key(service, creator_id):
        raise ValueError("Invalid creator name key")
    if mode == "text":
        value = plain_text(value, 256)
    elif mode == "account":
        if not isinstance(value, str):
            raise ValueError("Invalid display-name account reference")
        target = value.split(":", 1)
        if len(target) != 2 or not valid_key(*target):
            raise ValueError("Invalid display-name account reference")
    else:
        raise ValueError("Invalid display-name mode")
    return service, creator_id, mode, value


def profile(legacy):
    """Lift a validated legacy file without altering any historical tombstones."""
    return {"format": FORMAT, "version": 1, "links": legacy["links"],
            "blacklist": legacy["blacklist"], "booru_queries": [],
            "booru_blacklist": [], "display_names": []}


def projection(doc):
    return {"format": LEGACY_FORMAT, "version": 1,
            "links": doc["links"], "blacklist": doc["blacklist"]}


def shape(doc):
    required = {"format", "version", *FIELDS[:-1]}
    if (not isinstance(doc, dict) or set(doc) not in (required, required | {"display_names"})
            or doc["format"] != FORMAT or type(doc["version"]) is not int or doc["version"] != 1
            or any(not isinstance(doc.get(field, []), list) for field in FIELDS)
            or sum(len(doc.get(field, [])) for field in FIELDS) > MAX_EDGES):
        raise ValueError("Unsupported creator profiles format or size")
    return {**doc, "display_names": doc.get("display_names", [])}


def normalized(*docs):
    links, blocked_links, queries, blocked_queries = set(), set(), set(), set()
    names = {}
    for doc in docs:
        doc = shape(doc)
        links.update(map(canonical, doc["links"]))
        blocked_links.update(map(canonical, doc["blacklist"]))
        queries.update(map(booru_row, doc["booru_queries"]))
        blocked_queries.update(map(booru_row, doc["booru_blacklist"]))
        local_names = {}
        for raw in doc["display_names"]:
            row = name_row(raw)
            if local_names.setdefault(row[:2], row) != row:
                raise ValueError("Conflicting display names for one creator key")
        # Reviewed existing names prevail over stale full-snapshot proposals.
        for key, row in local_names.items():
            names.setdefault(key, row)
    links.difference_update(blocked_links)
    queries.difference_update(blocked_queries)
    records = (links, blocked_links, queries, blocked_queries, names.values())
    if sum(map(len, records)) > MAX_EDGES:
        raise ValueError("Merged creator profile map is too large")
    return {"format": FORMAT, "version": 1,
            **{field: [list(row) for row in sorted(rows)] for field, rows in zip(FIELDS, records)}}


def validate(doc):
    doc = shape(doc)
    if normalized(doc) != doc:
        raise ValueError("Creator profiles must be canonical, sorted, unique and disjoint from their blacklists")
    return doc


def parse(path):
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversized creator profile file")
    return validate(json.loads(raw, object_pairs_hook=unique_object))


def encode(doc):
    raw = (json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversized merged creator profile file")
    return raw


def merged(current, legacy, proposal, prefer_proposal_names=False, reject_name_conflicts=False):
    validate_legacy(legacy)
    # Include current v1 even when an older client/maintainer has made a
    # separately reviewed link-only update after the last profiles publication.
    # Never subtract any previously published tombstone.
    if reject_name_conflicts:
        existing = {tuple(row[:2]): row for row in current["display_names"]}
        if any(tuple(row[:2]) in existing and existing[tuple(row[:2])] != row for row in proposal["display_names"]):
            raise ValueError("Published display names changed since submission; sync and review again or use manual publication")
    docs = (proposal, current, profile(legacy)) if prefer_proposal_names else (current, profile(legacy), proposal)
    out = validate(normalized(*docs))
    validate_legacy(projection(out))
    return out


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("snapshot", type=Path)
    cli.add_argument("--legacy", type=Path, help="Current link-only feed")
    cli.add_argument("--merge", type=Path, metavar="REVIEWED_JSON")
    cli.add_argument("--output", type=Path, help="Merged full profiles output")
    cli.add_argument("--legacy-output", type=Path, help="Compatible link-only output")
    cli.add_argument("--prefer-proposal-names", action="store_true",
                     help="Explicit reviewed choice: overwrite existing names for keys in this proposal")
    cli.add_argument("--reject-name-conflicts", action="store_true")
    args = cli.parse_args()
    current = parse(args.snapshot)
    if args.merge:
        if not args.legacy or not args.output or not args.legacy_output:
            cli.error("merge requires --legacy, --output and --legacy-output")
        current = merged(current, parse_legacy(args.legacy), parse(args.merge), args.prefer_proposal_names, args.reject_name_conflicts)
        # Encode/validate both before any write; a publication commit swaps both.
        full_bytes, legacy_bytes = encode(current), encode(projection(current))
        args.output.write_bytes(full_bytes)
        args.legacy_output.write_bytes(legacy_bytes)
    elif args.output or args.legacy_output or args.prefer_proposal_names or args.reject_name_conflicts:
        cli.error("output/name options require --merge")
    elif args.legacy:
        legacy = parse_legacy(args.legacy)
        validate_legacy(legacy)
        if projection(current) != legacy:
            print("Warning: published legacy and profile links differ; the next reviewed profile publication will reconcile their union, including all tombstones.", file=sys.stderr)
    print("Validated creator profiles: " + ", ".join(f"{field}={len(current[field]):,}" for field in FIELDS))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError) as exc:
        sys.exit(str(exc))
