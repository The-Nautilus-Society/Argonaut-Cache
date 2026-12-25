#!/usr/bin/env python3
"""Recount MD5 and media statistics without changing any published cache archive."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile

from validate_contribution import (
    FORMAT, MAX_FILE, MAX_FILES, MAX_ROWS, SITE, archive_name, json_object,
    parse_archive, post_index, record_published_ids, read_blob, require, sha,
    MEDIA_KEYS, media_counts, valid_media_counts,
)

MANIFEST = "booru-cache/manifest-v2.json"
MAX_MANIFEST = 4 << 20
MAX_TOTAL_ROWS = 40_000_000
MAX_TOTAL_ARCHIVES = 4096
MAX_TOTAL_ARCHIVE_BYTES = 4 << 30


def index(manifest):
    """Check that the union references exactly the named pack files and posts."""
    require((manifest["format"], manifest["version"]) == (FORMAT, 2), "expected V2 manifest")
    packs = {}
    archive_union = {}
    total = None
    for pack in manifest["packs"]:
        site = pack["booru"]
        if site is None:
            require(total is None, "repeated aggregate pack")
            total = pack
            continue
        require(isinstance(site, str) and SITE.fullmatch(site) and site not in packs,
                "invalid or repeated published site")
        require(type(pack["posts"]) is int and 0 <= pack["posts"] <= MAX_ROWS,
                "invalid published site size")
        require(len(pack["files"]) <= MAX_FILES, "too many published site files")
        for row in pack["files"]:
            name = row["file"]
            require(archive_name(site, name) == row["sha256"] and name not in archive_union,
                    "invalid or repeated published archive")
            require(type(row["bytes"]) is int and 0 < row["bytes"] <= MAX_FILE
                    and type(row["posts"]) is int and 0 < row["posts"] <= 500_000,
                    "invalid published shard size")
            archive_union[name] = row
        require(sum(row["posts"] for row in pack["files"]) == pack["posts"],
                "published site post total mismatch")
        packs[site] = pack
    require(total is not None and packs
            and len(total["files"]) == len(archive_union) <= MAX_TOTAL_ARCHIVES
            and {row["file"]: row for row in total["files"]} == archive_union
            and type(total["posts"]) is int
            and total["posts"] == sum(pack["posts"] for pack in packs.values()) <= MAX_TOTAL_ROWS
            and sum(row["bytes"] for row in archive_union.values()) <= MAX_TOTAL_ARCHIVE_BYTES,
            "published aggregate files or totals are inconsistent or exceed recount limits")
    return total, packs


class HashCounter:
    """Track exact counts with one disk-backed distinct table and small batches."""
    def __init__(self, conn):
        self.conn = conn
        # This DB is disposable, and is never used as a source of publication.
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("PRAGMA cache_size=-131072")
        conn.execute("CREATE TABLE hashes (md5 BLOB PRIMARY KEY, site INTEGER NOT NULL) WITHOUT ROWID")
        self.batch = set()
        self.missing = 0

    def flush(self):
        self.conn.executemany(
            "INSERT INTO hashes VALUES (?,?) ON CONFLICT(md5) DO UPDATE SET site=excluded.site "
            "WHERE hashes.site != excluded.site", ((md5, self.site) for md5 in sorted(self.batch)),
        )
        self.batch.clear()

    def record(self, md5):
        if md5 is None:
            self.missing += 1
        else:
            self.batch.add(md5)
            if len(self.batch) >= 16_384:
                self.flush()

    def start_site(self, site):
        self.site = site
        self.before = self.conn.total_changes
        self.missing = 0

    def finish_site(self):
        self.flush()
        self.conn.commit()
        return {"uniqueFiles": self.conn.total_changes - self.before, "postsWithoutMd5": self.missing}


def recount(base, raw, scratch, read=read_blob):
    aggregate, packs = index(json_object(raw))
    counts = {}
    media_sites = {}
    with closing(sqlite3.connect(scratch / "hashes.sqlite3")) as conn, \
            closing(sqlite3.connect(scratch / "posts.sqlite3")) as posts:
        hashes = HashCounter(conn)
        post_index(posts)
        missing = 0
        for number, (site, pack) in enumerate(packs.items(), 1):
            hashes.start_site(number)
            posts.execute("DELETE FROM posts")
            seen = 0
            media = media_counts()

            def collect_media(kind):
                media[kind] += 1

            for row in pack["files"]:
                data = read(base, "booru-cache/" + row["file"], MAX_FILE)
                require(len(data) == row["bytes"] and sha(data) == row["sha256"],
                        "published archive does not match manifest")
                ids, digest, _ = parse_archive(
                    site, data, strict=False, on_md5=hashes.record, on_media=collect_media,
                    published_sha=row["sha256"],
                )
                require(len(ids) == row["posts"] and (not row.get("content") or row["content"] == digest),
                        "published archive post count or content digest mismatch")
                record_published_ids(posts, ids)
                seen += len(ids)
                require(seen <= MAX_ROWS, "published site exceeds shard limits")
            posts.commit()
            require(seen == pack["posts"], "published site post total mismatch")
            counts[site] = hashes.finish_site()
            media_sites[site] = media
            missing += counts[site]["postsWithoutMd5"]
            print(f"Counted {site}: {seen:,} posts", file=sys.stderr, flush=True)
        (unique,) = conn.execute("SELECT count(*) FROM hashes").fetchone()
    result = {"base": base, "manifestSha256": sha(raw), "sites": counts,
              "aggregate": {"uniqueFiles": unique, "postsWithoutMd5": missing},
              "mediaSites": media_sites,
              "mediaAggregate": {key: sum(m[key] for m in media_sites.values()) for key in MEDIA_KEYS}}
    # Consult the same invariant checks used on the publication side.
    check_counts(result, aggregate, packs)
    return result


def valid_counts(pair, posts):
    return (isinstance(pair, dict) and pair.keys() == {"uniqueFiles", "postsWithoutMd5"}
            and all(type(n) is int and 0 <= n <= posts for n in pair.values())
            and sum(pair.values()) <= posts)


def check_counts(plan, aggregate, packs):
    sites, whole = plan["sites"], plan["aggregate"]
    require(sites.keys() == packs.keys()
            and all(valid_counts(sites[name], row["posts"]) for name, row in packs.items())
            and valid_counts(whole, aggregate["posts"]), "invalid recount output")
    uniques = [row["uniqueFiles"] for row in sites.values()]
    require(whole["postsWithoutMd5"] == sum(row["postsWithoutMd5"] for row in sites.values())
            and max(uniques) <= whole["uniqueFiles"] <= sum(uniques), "invalid aggregate counts")
    media_sites, media_whole = plan["mediaSites"], plan["mediaAggregate"]
    require(media_sites.keys() == packs.keys()
            and all(valid_media_counts(media_sites[site], pack["posts"]) for site, pack in packs.items())
            and valid_media_counts(media_whole, aggregate["posts"])
            and all(media_whole[key] == sum(site[key] for site in media_sites.values()) for key in MEDIA_KEYS),
            "invalid media counts")


def with_counts(raw, plan):
    require(sha(raw) == plan["manifestSha256"], "published manifest changed; recount again")
    manifest = json_object(raw)
    aggregate, packs = index(manifest)
    check_counts(plan, aggregate, packs)
    for site, row in packs.items():
        row["hashCounts"] = plan["sites"][site]
        row["mediaCounts"] = plan["mediaSites"][site]
    aggregate["hashCounts"] = plan["aggregate"]
    aggregate["mediaCounts"] = plan["mediaAggregate"]
    return manifest


def stats_present(raw):
    aggregate, packs = index(json_object(raw))
    try:
        check_counts({"sites": {site: pack["hashCounts"] for site, pack in packs.items()},
                      "aggregate": aggregate["hashCounts"],
                      "mediaSites": {site: pack["mediaCounts"] for site, pack in packs.items()},
                      "mediaAggregate": aggregate["mediaCounts"]}, aggregate, packs)
    except (KeyError, ValueError):
        return False
    return True


def output(name, value):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        print(f"{name}={value}", file=out)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("preflight", "scan", "stage"))
    cli.add_argument("base")
    cli.add_argument("--when-missing", action="store_true")
    args = cli.parse_args()
    require(re.fullmatch(r"[0-9a-f]{40}", args.base), "expected an exact trusted Git commit")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    require(head == args.base, "checkout does not match trusted Git commit")
    raw = read_blob(args.base, MANIFEST, MAX_MANIFEST)
    if args.mode == "preflight":
        needed = not args.when_missing or not stats_present(raw)
        output("needed", "true" if needed else "false")
    elif args.mode == "scan":
        with tempfile.TemporaryDirectory(prefix="argonaut-hash-counts-") as tmp:
            plan = recount(args.base, raw, Path(tmp))
        print(json.dumps(plan, indent=2))
        output("plan", json.dumps(plan, separators=(",", ":")))
    else:
        plan = json.loads(os.environ["RECOUNT_PLAN"])
        require(plan["base"] == args.base, "recount plan is for a different commit")
        manifest = Path(MANIFEST)
        require(manifest.is_file() and not manifest.is_symlink() and manifest.read_bytes() == raw,
                "standalone manifest checkout differs from the counted manifest")
        updated = with_counts(raw, plan)
        if updated != json_object(raw):
            manifest.write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print(f"Cache recount refused: {exc}" if type(exc) is ValueError else
              "Cache recount failed on malformed data or unavailable local resources.", file=sys.stderr)
        sys.exit(1)
