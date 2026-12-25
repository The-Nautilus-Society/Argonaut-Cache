#!/usr/bin/env python3
"""Validate/merge creator profiles in expanded v1 and grouped v2/v3 formats."""

import argparse
import json
import re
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
TARGET_BOORUS = {f"booru:{key}": key for key in BOORUS}
SOCIAL_TARGETS = frozenset(f"social:{key}" for key in ("x", "bluesky", "instagram", "deviantart", "pixiv"))
SOCIAL_FIELDS = ("social_queries", "social_blacklist")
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


def social_row(row):
    """Normalize only explicit, public identifiers; do not infer identity."""
    if not isinstance(row, list) or len(row) != 4:
        raise ValueError("Expected a four-field social query row")
    service, creator_id, target, value = row
    if (not valid_key(service, creator_id) or not isinstance(target, str) or target not in SOCIAL_TARGETS
            or not isinstance(value, str) or not value.isascii()):
        raise ValueError("Invalid creator, social target or identifier")
    value = value.lower()
    patterns = {
        "social:x": r"[a-z0-9_]{1,15}",
        "social:instagram": r"(?!\.)(?!.*\.\.)[a-z0-9_.]{1,30}(?<!\.)",
        "social:deviantart": r"[a-z0-9](?:[a-z0-9-]{0,18}[a-z0-9])?",
        "social:pixiv": r"[1-9][0-9]{0,19}",
    }
    if target == "social:bluesky":
        labels = value.split(".")
        valid = (len(value) <= 253 and len(labels) >= 2 and
                 re.fullmatch(r"[a-z][a-z0-9-]{0,62}", labels[-1]) is not None and
                 all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels))
    else:
        valid = re.fullmatch(patterns[target], value) is not None
    if not valid:
        raise ValueError("Invalid normalized public social handle or Pixiv ID")
    return service, creator_id, target, value


def booru_projection(doc):
    """Strip v3-only expanded social rows for older profile clients."""
    return {key: value for key, value in doc.items() if key not in SOCIAL_FIELDS}


def social_union(*docs):
    rows = [set(), set()]
    for doc in docs:
        for values, field in zip(rows, SOCIAL_FIELDS):
            values.update(map(social_row, doc.get(field, [])))
    rows[0].difference_update(rows[1])
    return {field: [list(row) for row in sorted(values)] for field, values in zip(SOCIAL_FIELDS, rows)}


def validate_full(doc):
    base = validate(booru_projection(doc))
    if any(not isinstance(doc.get(field), list) for field in SOCIAL_FIELDS):
        raise ValueError("Invalid expanded social query fields")
    if sum(len(doc[field]) for field in (*FIELDS, *SOCIAL_FIELDS)) > MAX_EDGES:
        raise ValueError("Expanded creator profile map is too large")
    normalized_doc = {**base, **social_union(doc)}
    if normalized_doc != doc:
        raise ValueError("Social queries must be canonical, sorted, unique and disjoint from their blacklists")
    return normalized_doc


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
    for field in SOCIAL_FIELDS:
        for service, _, target, _ in doc.get(field, []):
            site_keys.update((f"service:{service}", target))
    for service, _, mode, value in doc["display_names"]:
        site_keys.add(f"service:{service}")
        if mode == "account":
            site_keys.add(f"service:{value.split(':', 1)[0]}")
    return site_keys


def valid_site_key(key):
    return (isinstance(key, str) and
            (key in TARGET_BOORUS or key in SOCIAL_TARGETS or key.startswith("service:") and valid_key(key[8:], "1")))


def validate_registry(sites):
    if (not isinstance(sites, list) or len(sites) > MAX_SITES
            or any(not valid_site_key(key) for key in sites) or len(sites) != len(set(sites))):
        raise ValueError("Invalid or duplicate site registry key")
    return sites


def require_registered(doc, registry):
    missing = referenced_sites(doc).difference(registry)
    if missing:
        raise ValueError("Unregistered creator-profile site keys (maintainer must register first): " + ", ".join(sorted(missing)))


def compact(doc, registry=(), include_known=True, version=2):
    """Project grouped Booru v2 or all-target v3 using stable numeric IDs."""
    if version == 2:
        doc = booru_projection(doc)
    elif version != 3:
        raise ValueError("Unsupported compact creator profile version")
    site_keys = referenced_sites(doc)
    if include_known:
        site_keys.update(TARGET_BOORUS)
        if version == 3:
            site_keys.update(SOCIAL_TARGETS)
    sites = list(registry) + sorted(site_keys.difference(registry))
    if len(sites) > MAX_SITES:
        raise ValueError("Creator profile site registry exceeds the allowed size")
    ids = {key: i for i, key in enumerate(sites, 1)}

    def service_id(service):
        return ids[f"service:{service}"]

    out = {"format": FORMAT, "version": version, "sites": sites}
    for field in ("links", "blacklist"):
        out[field] = [[service_id(s1), i1, service_id(s2), i2] for s1, i1, s2, i2 in doc[field]]
    for (expanded_field, compact_field), social_field in zip(QUERY_FIELDS, SOCIAL_FIELDS):
        groups = {}
        for service, creator_id, booru, query in doc[expanded_field]:
            groups.setdefault((service, creator_id, query), set()).add(ids[f"booru:{booru}"])
        if version == 3:
            for service, creator_id, target, query in doc.get(social_field, []):
                groups.setdefault((service, creator_id, query), set()).add(ids[target])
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
    """Strictly validate grouped documents before returning expanded rows."""
    if (set(doc) != {"format", "version", *V2_FIELDS} or doc["format"] != FORMAT
            or type(doc["version"]) is not int or doc["version"] not in (2, 3)
            or any(not isinstance(doc[field], list) for field in V2_FIELDS)):
        raise ValueError("Unsupported grouped creator profiles format")
    sites = validate_registry(doc["sites"])
    version = doc["version"]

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
    for (expanded_field, compact_field), social_field in zip(QUERY_FIELDS, SOCIAL_FIELDS):
        rows, social_rows = [], []
        for group in doc[compact_field]:
            service, creator_id, query, targets = four_fields(group)
            max_targets = len(TARGET_BOORUS) + (len(SOCIAL_TARGETS) if version == 3 else 0)
            if not isinstance(targets, list) or not 0 < len(targets) <= max_targets:
                raise ValueError("Invalid, empty or oversized grouped query targets")
            count += len(targets)
            if count > MAX_EDGES:
                raise ValueError("Expanded creator profile map is too large")
            for target in targets:
                key = site_key(target, "")
                creator_service = site_key(service, "service:")
                if key in TARGET_BOORUS:
                    rows.append(list(booru_row([creator_service, creator_id, TARGET_BOORUS[key], query])))
                elif version == 3 and key in SOCIAL_TARGETS:
                    social_rows.append(list(social_row([creator_service, creator_id, key, query])))
                else:
                    raise ValueError("Invalid query target or profile version")
        out[expanded_field] = sorted(rows)
        if version == 3:
            out[social_field] = sorted(social_rows)
    names = []
    for row in doc["display_names"]:
        service, creator_id, mode, value = four_fields(row)
        if mode == "account":
            if not isinstance(value, list) or len(value) != 2 or not isinstance(value[1], str):
                raise ValueError("Invalid grouped display-name account reference")
            value = site_key(value[0], "service:") + ":" + value[1]
        names.append([site_key(service, "service:"), creator_id, mode, value])
    out["display_names"] = names
    expanded = validate_full(out) if version == 3 else validate(out)
    # Reject unsorted, duplicate, split or unnormalized groups/targets.
    # The dictionary is local to this document; valid unused registered
    # keys are allowed, but never imported into the published dictionary.
    if compact(expanded, sites, include_known=False, version=version) != doc:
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
    if doc.get("version") in (2, 3):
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
    out = validate(normalized(*(booru_projection(doc) for doc in docs)))
    validate_legacy(projection(out))
    if any(any(field in doc for field in SOCIAL_FIELDS) for doc in docs):
        out = validate_full({**out, **social_union(*docs)})
    return out


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("snapshot", type=Path)
    cli.add_argument("--legacy", type=Path, help="Current link-only feed")
    cli.add_argument("--compact-feed", type=Path, help="Current published v2 feed; verify exact parity with v1")
    cli.add_argument("--social-feed", type=Path, help="Current published v3 feed; verify Booru projection and retain social data")
    cli.add_argument("--site-ids", type=Path, help="Authoritative maintainer-edited site registry")
    cli.add_argument("--previous-site-ids", type=Path, help="Previous authoritative registry; verify IDs are append-only")
    cli.add_argument("--merge", type=Path, metavar="REVIEWED_JSON")
    cli.add_argument("--output", type=Path, help="Merged full profiles output")
    cli.add_argument("--legacy-output", type=Path, help="Compatible link-only output")
    cli.add_argument("--compact-output", type=Path, help="Grouped v2 output (with or without merge)")
    cli.add_argument("--social-output", type=Path, help="Grouped v3 output (with or without merge)")
    cli.add_argument("--prefer-proposal-names", action="store_true",
                     help="Explicit reviewed choice: overwrite existing names for keys in this proposal")
    cli.add_argument("--reject-name-conflicts", action="store_true")
    args = cli.parse_args()
    current = parse(args.snapshot, version=1 if args.compact_feed or args.social_feed else None)
    if (args.compact_feed or args.social_feed) and not args.site_ids:
        cli.error("Published grouped feeds require --site-ids")
    registry = read_registry(args.site_ids) if args.site_ids else []
    if args.compact_feed:
        published = read_document(args.compact_feed)
        if expand(published) != current:
            raise ValueError("Published creator profile v1 and v2 feeds differ")
        embedded = published["sites"]
        if published["version"] != 2 or registry[:len(embedded)] != embedded:
            raise ValueError("Published compact site IDs must match the authoritative registry prefix")
    if args.social_feed:
        published = read_document(args.social_feed)
        expanded = expand(published)
        if published["version"] != 3 or booru_projection(expanded) != current:
            raise ValueError("Published creator profile v1 and v3 Booru rows differ")
        embedded = published["sites"]
        if registry[:len(embedded)] != embedded:
            raise ValueError("Published v3 site IDs must match the authoritative registry prefix")
        encode(expanded)  # Bound the fully expanded authoritative snapshot.
        current = expanded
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
        if (args.social_feed and not args.social_output) or (args.social_output and not args.social_feed) or (
                any(field in proposal for field in SOCIAL_FIELDS) and not args.social_feed):
            cli.error("A v3 merge requires both the current --social-feed and --social-output")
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
        if args.social_feed:
            encode(current)  # Bound all expanded records before writing projections.
        full_bytes, legacy_bytes = encode(booru_projection(current)), encode(projection(current))
        if args.site_ids:
            require_registered(current, registry)
        compact_bytes = encode(compact(current, registry, include_known=not args.site_ids)) if args.compact_output else None
        social_bytes = encode(compact(current, registry, include_known=not args.site_ids, version=3)) if args.social_output else None
        args.output.write_bytes(full_bytes)
        args.legacy_output.write_bytes(legacy_bytes)
        if args.compact_output:
            args.compact_output.write_bytes(compact_bytes)
        if args.social_output:
            args.social_output.write_bytes(social_bytes)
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
    if args.social_output and not args.merge:
        if args.site_ids:
            require_registered(current, registry)
        args.social_output.write_bytes(encode(compact(current, registry, include_known=not args.site_ids, version=3)))
    print("Validated creator profiles: " + ", ".join(f"{field}={len(current[field]):,}" for field in (*FIELDS, *SOCIAL_FIELDS) if field in current))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError) as exc:
        sys.exit(str(exc))
