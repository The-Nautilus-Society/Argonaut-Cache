#!/usr/bin/env python3
"""Validate/merge creator profiles in expanded v1 and grouped v2 formats."""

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
QUERY_FIELDS = (("booru_queries", "queries"), ("booru_blacklist", "query_blacklist"))
V2_FIELDS = ("sites", "links", "blacklist", "queries", "query_blacklist", "display_names")
# A typed target namespace allows future validated targets without guessing
# identities. Only the existing built-in Booru IDs are accepted today.
TARGET_BOORUS = {f"booru:{key}": key for key in BOORUS}
MAX_SITES = 4096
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


def referenced_sites(doc):
    site_keys = set()
    for field in ("links", "blacklist"):
        for service, _, other_service, _ in doc[field]:
            site_keys.update((f"service:{service}", f"service:{other_service}"))
    for expanded_field, _ in QUERY_FIELDS:
        for service, _, booru, _ in doc[expanded_field]:
            site_keys.update((f"service:{service}", f"booru:{booru}"))
    for service, _, mode, value in doc["display_names"]:
        site_keys.add(f"service:{service}")
        if mode == "account":
            site_keys.add(f"service:{value.split(':', 1)[0]}")
    return site_keys


def valid_site_key(key):
    return (isinstance(key, str) and
            (key in TARGET_BOORUS or key.startswith("service:") and valid_key(key[8:], "1")))


def validate_registry(sites):
    if (not isinstance(sites, list) or len(sites) > MAX_SITES
            or any(not valid_site_key(key) for key in sites) or len(sites) != len(set(sites))):
        raise ValueError("Invalid or duplicate site registry key")
    return sites


def require_registered(doc, registry):
    missing = referenced_sites(doc).difference(registry)
    if missing:
        raise ValueError("Unregistered creator-profile site keys (maintainer must register first): " + ", ".join(sorted(missing)))


def compact(doc, registry=(), include_known=True):
    """Project canonical v1 using stable 1-based IDs in a chosen registry."""
    site_keys = referenced_sites(doc)
    if include_known:
        site_keys.update(TARGET_BOORUS)
    sites = list(registry) + sorted(site_keys.difference(registry))
    if len(sites) > MAX_SITES:
        raise ValueError("Creator profile site registry exceeds the allowed size")
    ids = {key: i for i, key in enumerate(sites, 1)}

    def service_id(service):
        return ids[f"service:{service}"]

    out = {"format": FORMAT, "version": 2, "sites": sites}
    for field in ("links", "blacklist"):
        out[field] = [[service_id(s1), i1, service_id(s2), i2] for s1, i1, s2, i2 in doc[field]]
    for expanded_field, compact_field in QUERY_FIELDS:
        groups = {}
        for service, creator_id, booru, query in doc[expanded_field]:
            groups.setdefault((service, creator_id, query), set()).add(ids[f"booru:{booru}"])
        out[compact_field] = [[service_id(service), creator_id, query, sorted(targets)]
                              for (service, creator_id, query), targets in sorted(groups.items())]
    names = []
    for service, creator_id, mode, value in doc["display_names"]:
        if mode == "account":
            target_service, target_id = value.split(":", 1)
            value = [service_id(target_service), target_id]
        names.append([service_id(service), creator_id, mode, value])
    out["display_names"] = names
    return out


def expand(doc):
    """Strictly validate the grouped document before returning expanded v1."""
    if (set(doc) != {"format", "version", *V2_FIELDS} or doc["format"] != FORMAT
            or type(doc["version"]) is not int or doc["version"] != 2
            or any(not isinstance(doc[field], list) for field in V2_FIELDS)):
        raise ValueError("Unsupported grouped creator profiles format")
    sites = validate_registry(doc["sites"])

    def site_key(index, prefix):
        if type(index) is not int or not 1 <= index <= len(sites) or not sites[index-1].startswith(prefix):
            raise ValueError("Invalid site ID or wrong site namespace")
        return sites[index-1][len(prefix):]

    def four_fields(row):
        if not isinstance(row, list) or len(row) != 4:
            raise ValueError("Expected a four-field grouped row")
        return row

    out = {"format": FORMAT, "version": 1}
    for field in ("links", "blacklist"):
        out[field] = []
        for row in doc[field]:
            s1, i1, s2, i2 = four_fields(row)
            out[field].append([site_key(s1, "service:"), i1, site_key(s2, "service:"), i2])
    count = sum(len(doc[field]) for field in ("links", "blacklist", "display_names"))
    for expanded_field, compact_field in QUERY_FIELDS:
        rows = []
        for group in doc[compact_field]:
            service, creator_id, query, targets = four_fields(group)
            if not isinstance(targets, list) or not 0 < len(targets) <= len(TARGET_BOORUS):
                raise ValueError("Invalid, empty or oversized grouped query targets")
            count += len(targets)
            if count > MAX_EDGES:
                raise ValueError("Expanded creator profile map is too large")
            for target in targets:
                rows.append(list(booru_row([site_key(service, "service:"), creator_id,
                                            site_key(target, "booru:"), query])))
        out[expanded_field] = sorted(rows)
    names = []
    for row in doc["display_names"]:
        service, creator_id, mode, value = four_fields(row)
        if mode == "account":
            if not isinstance(value, list) or len(value) != 2 or not isinstance(value[1], str):
                raise ValueError("Invalid grouped display-name account reference")
            value = site_key(value[0], "service:") + ":" + value[1]
        names.append([site_key(service, "service:"), creator_id, mode, value])
    out["display_names"] = names
    expanded = validate(out)
    # Reject unsorted, duplicate, split or unnormalized groups/targets.
    # The dictionary is local to this document; valid unused registered
    # keys are allowed, but never imported into the published dictionary.
    if compact(expanded, sites, include_known=False) != doc:
        raise ValueError("Grouped creator profiles must have canonical, sorted rows")
    return expanded


def read_json(path):
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversized creator profile file")
    return json.loads(raw, object_pairs_hook=unique_object)


def read_registry(path):
    raw = read_json(path)
    # The first public registry was an array; retain read compatibility for
    # migration and previous-prefix validation. Explicit numbered keys are
    # canonical, contiguous and resolved numerically, never by object order.
    if isinstance(raw, dict):
        keys = [str(i) for i in range(1, len(raw) + 1)] if len(raw) <= MAX_SITES else []
        if len(keys) != len(raw) or set(raw) != set(keys):
            raise ValueError("Site registry IDs must be contiguous canonical positive numbers")
        raw = [raw[key] for key in keys]
    return validate_registry(raw)


def read_document(path):
    doc = read_json(path)
    if not isinstance(doc, dict):
        raise ValueError("Unsupported creator profiles format")
    return doc


def parse(path, version=None):
    doc = read_document(path)
    if version is not None and doc.get("version") != version:
        raise ValueError("Unexpected creator profiles format or version")
    if doc.get("version") == 2:
        expanded = expand(doc)
        encode(expanded)  # The legacy public feed must fit its existing limit too.
        return expanded
    return validate(doc)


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
    cli.add_argument("--compact-feed", type=Path, help="Current published v2 feed; verify exact parity with v1")
    cli.add_argument("--site-ids", type=Path, help="Authoritative maintainer-edited site registry")
    cli.add_argument("--previous-site-ids", type=Path, help="Previous authoritative registry; verify IDs are append-only")
    cli.add_argument("--merge", type=Path, metavar="REVIEWED_JSON")
    cli.add_argument("--output", type=Path, help="Merged full profiles output")
    cli.add_argument("--legacy-output", type=Path, help="Compatible link-only output")
    cli.add_argument("--compact-output", type=Path, help="Grouped v2 output (with or without merge)")
    cli.add_argument("--prefer-proposal-names", action="store_true",
                     help="Explicit reviewed choice: overwrite existing names for keys in this proposal")
    cli.add_argument("--reject-name-conflicts", action="store_true")
    args = cli.parse_args()
    current = parse(args.snapshot, version=1 if args.compact_feed else None)
    if args.compact_feed and not args.site_ids:
        cli.error("--compact-feed requires --site-ids")
    registry = read_registry(args.site_ids) if args.site_ids else []
    if args.compact_feed:
        published = read_document(args.compact_feed)
        if expand(published) != current:
            raise ValueError("Published creator profile v1 and v2 feeds differ")
        embedded = published["sites"]
        if registry[:len(embedded)] != embedded:
            raise ValueError("Published compact site IDs must match the authoritative registry prefix")
    if args.site_ids:
        require_registered(current, registry)
    if args.previous_site_ids:
        if not args.site_ids:
            cli.error("--previous-site-ids requires --site-ids")
        previous = read_registry(args.previous_site_ids)
        if registry[:len(previous)] != previous:
            raise ValueError("Published site registry must preserve all previous IDs in order")
    if args.merge:
        if not args.legacy or not args.output or not args.legacy_output:
            cli.error("merge requires --legacy, --output and --legacy-output")
        proposal = parse(args.merge)
        legacy = parse_legacy(args.legacy)
        if args.site_ids:
            # Reject unregistered references before merging, even when a
            # tombstone might suppress the same input. Proposal-only unused
            # registry entries never enter the shared registry.
            require_registered(proposal, registry)
            require_registered(profile(legacy), registry)
        current = merged(current, legacy, proposal, args.prefer_proposal_names, args.reject_name_conflicts)
        # Encode all compatible outputs before any write; one publication commit
        # swaps the complete set, never a partially generated feed.
        full_bytes, legacy_bytes = encode(current), encode(projection(current))
        if args.site_ids:
            require_registered(current, registry)
        compact_bytes = encode(compact(current, registry, include_known=not args.site_ids)) if args.compact_output else None
        args.output.write_bytes(full_bytes)
        args.legacy_output.write_bytes(legacy_bytes)
        if args.compact_output:
            args.compact_output.write_bytes(compact_bytes)
    elif args.output or args.legacy_output or args.prefer_proposal_names or args.reject_name_conflicts:
        cli.error("output/name options require --merge")
    elif args.legacy:
        legacy = parse_legacy(args.legacy)
        validate_legacy(legacy)
        if projection(current) != legacy:
            print("Warning: published legacy and profile links differ; the next reviewed profile publication will reconcile their union, including all tombstones.", file=sys.stderr)
    if args.compact_output and not args.merge:
        if args.site_ids:
            require_registered(current, registry)
        args.compact_output.write_bytes(encode(compact(current, registry, include_known=not args.site_ids)))
    print("Validated creator profiles: " + ", ".join(f"{field}={len(current[field]):,}" for field in FIELDS))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError) as exc:
        sys.exit(str(exc))
