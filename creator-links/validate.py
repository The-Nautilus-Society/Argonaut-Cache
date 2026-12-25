#!/usr/bin/env python3
"""Validate or review-merge the canonical public creator-link snapshot."""
import argparse
import json
from pathlib import Path
import re
import sys

FORMAT = "argonaut-creator-links"
MAX_BYTES = 32 * 1024 * 1024
MAX_EDGES = 250_000

def valid_key(service, creator_id):
    return (isinstance(service, str) and isinstance(creator_id, str)
            and re.fullmatch(r"[a-z0-9_-]{1,32}", service) is not None
            and 0 < len(creator_id.encode("utf-8")) <= 256
            and all(c.isalnum() or c in "_-.@+~" for c in creator_id))

def canonical(row):
    if not isinstance(row, list) or len(row) != 4:
        raise ValueError("Expected a four-field creator link pair")
    a, b = tuple(row[:2]), tuple(row[2:])
    if not valid_key(*a) or not valid_key(*b) or a == b:
        raise ValueError("Invalid creator key or self-link")
    return min(a,b) + max(a,b)

def unique_object(pairs):
    out = {}
    for key,value in pairs:
        if key in out:
            raise ValueError("Duplicate object key")
        out[key] = value
    return out

def parse(path):
    with open(path, "rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversized creator link file")
    doc = json.loads(raw, object_pairs_hook=unique_object)
    if (not isinstance(doc, dict) or set(doc) != {"format","version","links","blacklist"}
        or doc["format"] != FORMAT or type(doc["version"]) is not int or doc["version"] != 1
        or not isinstance(doc["links"],list) or not isinstance(doc["blacklist"],list)
        or len(doc["links"]) + len(doc["blacklist"]) > MAX_EDGES):
        raise ValueError("Unsupported creator links format or size")
    return doc

def normalized(*docs):
    links, blacklist = set(), set()
    for doc in docs:
        links.update(map(canonical, doc["links"]))
        blacklist.update(map(canonical, doc["blacklist"]))
    links.difference_update(blacklist)
    if len(links) + len(blacklist) > MAX_EDGES:
        raise ValueError("Merged creator link map is too large")
    return {"format":FORMAT,"version":1,"links":[list(r) for r in sorted(links)],
            "blacklist":[list(r) for r in sorted(blacklist)]}

def validate(doc):
    result = normalized(doc)
    if result != doc:
        raise ValueError("Creator link map is not canonical (duplicate, reversed, unordered or blacklisted positive pair). Run --merge with a reviewed contribution.")
    return len(result["links"]),len(result["blacklist"])

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot",type=Path)
    parser.add_argument("--merge",type=Path,metavar="REVIEWED_JSON",
                        help="Combine with a reviewed contribution; blacklist always wins")
    parser.add_argument("--output",type=Path,help="Output merged file; defaults to snapshot")
    args = parser.parse_args()
    doc = parse(args.snapshot)
    if args.merge:
        out = normalized(doc, parse(args.merge))
        raw = (json.dumps(out, ensure_ascii=False, separators=(",",":"))+"\n").encode()
        if len(raw) > MAX_BYTES:
            raise ValueError("Oversized merged creator link file")
        (args.output or args.snapshot).write_bytes(raw)
        doc = out
    elif args.output:
        parser.error("--output requires --merge")
    links,blacklist = validate(doc)
    print(f"Validated {links:,} creator links and {blacklist:,} blacklist pairs")

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as e:
        sys.exit(str(e))
