#!/usr/bin/env python3
"""Validate a private one-site cache contribution. Never publishes or deletes files."""
import argparse
from contextlib import closing
import hashlib
import json
import re
import resource
import shutil
import sqlite3
import tempfile
import subprocess
import sys
import os
from urllib.parse import urlsplit

FORMAT = "stashddl-booru-cache"
SITE = re.compile(r"[a-z0-9]{1,32}", re.ASCII)
SHA = re.compile(r"[0-9a-f]{64}", re.ASCII)
ID = re.compile(rb"[A-Za-z0-9_-]{1,64}", re.ASCII)
HASH = re.compile(rb"[0-9a-fA-F]{32}", re.ASCII)
UNSIGNED = re.compile(rb"0|[1-9][0-9]{0,8}", re.ASCII)
ENTRIES = {b"pack.json": 4 << 20, b"tags.txt": 48 << 20, b"posts.tsv": 128 << 20}
HEADER = b"# booru\tpost\tmd5\tfile_url\twidth\theight\ttags"
MAX_FILE = 48_000_000
MAX_FILES = 120
MAX_SHARD_ROWS = 500_000
MAX_ROWS = MAX_FILES * MAX_SHARD_ROWS

# One immutable TBIB shard from the legacy published snapshot has an expanded
# posts.tsv just over the current 128 MiB cap. Pin its exact SHA and member
# size; newly proposed bytes and all other members retain their original caps.
LEGACY_TBIB_SHA = "41e14a5c92f8b14c63f704fcbfb6e67fc2eede5d81b99e857cfc29a2a9f8ab4e"
LEGACY_TBIB_POSTS_SIZE = 139_776_720


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def site_digest(names):
    # Content-addressed filenames commit to the complete immutable site pack.
    return sha("\n".join(sorted(names)).encode("ascii"))


def json_object(data):
    def no_duplicates(pairs):
        out = dict(pairs)
        require(len(out) == len(pairs), "duplicate JSON field")
        return out
    obj = json.loads(data, object_pairs_hook=no_duplicates)
    require(isinstance(obj, dict), "expected a JSON object")
    return obj


def read_blob(commit, path, maximum):
    # Only regular Git blobs, never checkout, symlinks, filters or submodules.
    out = subprocess.check_output(["git", "ls-tree", "-z", commit, "--", path])
    require(out and out.count(b"\0") == 1, "expected exactly one file")
    meta, actual = out[:-1].split(b"\t", 1)
    mode, kind, oid = meta.split()
    require(actual == path.encode() and mode == b"100644" and kind == b"blob",
            "expected a regular non-executable file")
    size = int(subprocess.check_output(["git", "cat-file", "-s", oid]))
    require(0 < size <= maximum, "file size outside validation limit")
    return subprocess.check_output(["git", "cat-file", "blob", oid])


def limited_7zip(command, limit):
    # Enforce output size even if the decompressor's reported member size lies.
    def caps():
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
        resource.setrlimit(resource.RLIMIT_AS, (768 << 20, 768 << 20))
    with tempfile.TemporaryFile() as output:
        result = subprocess.run(command, stdout=output, stderr=subprocess.DEVNULL,
                                stdin=subprocess.DEVNULL, timeout=90, preexec_fn=caps)
        require(result.returncode == 0, "7-Zip rejected the archive or a resource cap was reached")
        output.seek(0)
        return output.read(limit + 1)


def entries(data, *, posts_limit=None):
    """Read flat members from verified 7z bytes; never extract paths to disk."""
    binary = shutil.which("7zz") or shutil.which("7z")
    require(binary, "7-Zip is required (7zz or 7z)")
    with tempfile.NamedTemporaryFile(suffix=".7z") as archive:
        archive.write(data)
        archive.flush()
        options = ["-t7z", "-p-", "-mmt1", "--", archive.name]
        listing = limited_7zip([binary, "l", "-ba", "-slt", *options], 128 << 10)
        sizes = {}
        for record in listing.strip().split(b"\n\n"):
            fields = {}
            for line in record.split(b"\n"):
                key, sep, value = line.partition(b" = ")
                require(sep and key not in fields, "invalid 7-Zip member listing")
                fields[key] = value
            name = fields.get(b"Path")
            mode = fields.get(b"Attributes", b"").partition(b" ")[2]
            raw_size = fields.get(b"Size", b"")
            require(name in ENTRIES and name not in sizes
                    and fields.get(b"Encrypted") == b"-" and fields.get(b"Folder", b"-") == b"-"
                    and b"Symbolic Link" not in fields and b"Hard Link" not in fields
                    and (not mode or mode.startswith(b"-")) and b"D" not in fields.get(b"Attributes", b"")[:1]
                    and UNSIGNED.fullmatch(raw_size), "unexpected, duplicate, linked, or encrypted 7z member")
            size = int(raw_size)
            limit = posts_limit if name == b"posts.tsv" and posts_limit is not None else ENTRIES[name]
            require(size <= limit, "expanded member exceeds limit")
            sizes[name] = size
        require(set(sizes) == set(ENTRIES), "archive must have exactly three V2 members")
        out = {}
        for name, size in sizes.items():
            member = limited_7zip([binary, "x", "-so", "-spd", "-bd", *options, name.decode()], size + 1)
            require(len(member) == size, "expanded member failed declared size check")
            out[name] = member
        return out


def archive_name(site, name):
    require(isinstance(name, str) and re.fullmatch(fr"v2-{site}-[0-9a-f]{{64}}\.7z", name),
            "unexpected archive name")
    return name[-67:-3]


def public_pattern(value):
    require(isinstance(value, dict) and set(value) == {"prefix", "suffix", "sharded"},
            "invalid URL pattern")
    prefix, suffix = value["prefix"], value["suffix"]
    require(isinstance(prefix, str) and re.fullmatch(r"https?://[A-Za-z0-9.-]+(?::[0-9]{1,5})?/[A-Za-z0-9_./~-]*", prefix)
            and prefix.endswith("/") and ".." not in prefix
            and isinstance(suffix, str) and re.fullmatch(r"\.[A-Za-z0-9]{1,8}", suffix)
            and type(value["sharded"]) is bool, "invalid or credential-bearing URL pattern")
    host = urlsplit(prefix).hostname
    require(re.fullmatch(r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}", host or "")
            and not host.endswith((".local", ".localhost", ".internal", ".test", ".invalid")),
            "URL pattern must have a public hostname")


MEDIA_KEYS = ("images", "videos", "gifs", "unknown")
# Mirror the client's original URL extension classifier. Do not infer from
# dimensions, post tags, URL queries, thumbnails, or unrecognized extensions.
IMAGE_EXTENSIONS = {"jpg", "jpeg", "jfif", "png", "webp", "avif", "bmp"}
VIDEO_EXTENSIONS = {"mp4", "m4v", "webm", "mov", "mkv"}


def media_counts():
    return dict.fromkeys(MEDIA_KEYS, 0)


def valid_media_counts(counts, posts):
    return (isinstance(counts, dict) and counts.keys() == set(MEDIA_KEYS)
            and all(type(n) is int and n >= 0 for n in counts.values())
            and sum(counts.values()) == posts)


def classify_extension(ext):
    ext = ext.lower()
    if ext in IMAGE_EXTENSIONS:
        return "images"
    if ext in VIDEO_EXTENSIONS:
        return "videos"
    if ext == "gif":
        return "gifs"
    return "unknown"


def classify_pattern(pattern):
    # Pattern suffixes are the original filename extension retained by V2.
    # Historical malformed patterns are unclassifiable, not guessed.
    try:
        public_pattern(pattern)
        return classify_extension(pattern["suffix"][1:])
    except (KeyError, TypeError, ValueError):
        return "unknown"


def classify_media(url, md5, patterns):
    if url.startswith(b"@"):
        if HASH.fullmatch(md5) and UNSIGNED.fullmatch(url[1:]):
            index = int(url[1:])
            if index < len(patterns):
                return patterns[index]
        return "unknown"
    # Some historical V2 archives retain literal original URLs. Read only the
    # extension from their path; never fetch, resolve, log, or expose the URL.
    if url:
        try:
            parts = urlsplit(url.decode("utf-8"))
            if parts.scheme in ("http", "https") and parts.hostname and not parts.username and not parts.password:
                _, sep, ext = parts.path.rsplit("/", 1)[-1].rpartition(".")
                if sep:
                    return classify_extension(ext)
        except (UnicodeError, ValueError):
            pass
    return "unknown"


def parse_archive(site, data, strict, *, on_md5=None, on_media=None, published_sha=None):
    """Parse one shard; collect MD5 bytes and/or known original-extension classes."""
    if not strict and site == "tbib" and published_sha == LEGACY_TBIB_SHA:
        require(sha(data) == published_sha, "legacy published archive checksum mismatch")
        pack = entries(data, posts_limit=LEGACY_TBIB_POSTS_SIZE)
    else:
        pack = entries(data)
    meta = json_object(pack[b"pack.json"])
    require((meta.get("format"), meta.get("version"), meta.get("booru")) == (FORMAT, 2, site),
            "archive format/version/site mismatch")
    tags, posts = pack[b"tags.txt"], pack[b"posts.tsv"]
    require(not tags or tags.endswith(b"\n"), "tags dictionary needs a final newline")
    count = tags.count(b"\n")
    urls = meta.get("urls", [])
    if strict:
        require(set(meta) <= {"format", "version", "booru", "exported", "fill", "urls"}
                and meta.get("exported") == 0 and meta.get("fill") == [],
                "proposal archive contains unexpected metadata")
        require(isinstance(urls, list) and len(urls) <= 16_384, "invalid URL dictionary")
        for v in urls:
            public_pattern(v)
        tags.decode("utf-8", errors="strict")
        require(not any(ch in tags for ch in (b"\r", b"\t", b"\0")), "invalid tag dictionary")
    media_patterns = [classify_pattern(p) for p in urls] if on_media is not None and isinstance(urls, list) else []
    digest = hashlib.sha256()
    for name in ENTRIES:
        v = pack[name]
        digest.update(len(v).to_bytes(8, "little"))
        digest.update(v)
    from io import BytesIO
    stream = BytesIO(posts)
    require(stream.readline() == HEADER + b"\n", "unexpected posts header")
    ids = set()
    site_bytes = site.encode()
    while row := stream.readline(65_537):
        require(len(row) <= 65_536 and row.endswith(b"\n"), "invalid or oversized TSV row")
        fields = row[:-1].split(b"\t", 7)
        require(len(fields) == 7 and fields[0] == site_bytes and ID.fullmatch(fields[1]),
                "invalid post row or site")
        _, post, md5, url, width, height, tag_ids = fields
        if strict:
            require(not md5 or HASH.fullmatch(md5), "invalid MD5 field")
            require(not url or (HASH.fullmatch(md5) and url.startswith(b"@")
                    and UNSIGNED.fullmatch(url[1:]) and int(url[1:]) < len(urls)),
                    "literal URL or invalid URL reference")
            require(all(not d or UNSIGNED.fullmatch(d) for d in (width, height)), "invalid dimensions")
            require(not tag_ids or all(UNSIGNED.fullmatch(t) and int(t) < count
                    for t in tag_ids.split(b",")), "invalid tag reference")
        require(post not in ids, "duplicate post ID in shard")
        ids.add(post)
        require(len(ids) <= MAX_SHARD_ROWS, "archive has too many rows")
        if on_md5 is not None:
            on_md5(bytes.fromhex(md5.decode("ascii")) if HASH.fullmatch(md5) else None)
        if on_media is not None:
            on_media(classify_media(url, md5, media_patterns))
    require(ids, "empty archive")
    return ids, digest.hexdigest(), count


def post_index(conn):
    # Disposable, file-backed index: at most one shard's IDs live in Python.
    conn.execute("PRAGMA journal_mode=OFF")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA cache_size=-131072")
    conn.execute("CREATE TABLE posts (id BLOB PRIMARY KEY, retained INTEGER NOT NULL) WITHOUT ROWID")


def record_published_ids(conn, ids, retained=True):
    cursor = conn.executemany(
        "INSERT OR IGNORE INTO posts VALUES (?,?)", ((post, int(retained)) for post in sorted(ids)),
    )
    require(cursor.rowcount == len(ids), "duplicate post ID in published shards")


def record_proposed_ids(conn, ids):
    # A replacement may restore an old removed ID once, never duplicate an
    # ID in a retained shard or a previously proposed shard.
    cursor = conn.executemany(
        "INSERT INTO posts VALUES (?,1) ON CONFLICT(id) DO UPDATE SET retained=1 WHERE retained=0",
        ((post,) for post in sorted(ids)),
    )
    require(cursor.rowcount == len(ids), "duplicate post ID across proposed shards")


def verify(base, head, site, read=read_blob):
    with tempfile.TemporaryDirectory(prefix="argonaut-validation-") as scratch:
        with closing(sqlite3.connect(os.path.join(scratch, "validation.sqlite3"))) as conn:
            post_index(conn)
            conn.execute("CREATE TABLE hashes (md5 BLOB PRIMARY KEY) WITHOUT ROWID")
            return verify_indexed(base, head, site, read, conn)


def verify_indexed(base, head, site, read, conn):
    require(SITE.fullmatch(site), "expected a named site; aggregate uploads are not supported")
    manifest_bytes = read(base, "booru-cache/manifest-v2.json", 4 << 20)
    manifest = json_object(manifest_bytes)
    require((manifest.get("format"), manifest.get("version")) == (FORMAT, 2), "expected V2 manifest")
    packs = manifest["packs"]
    named = [p for p in packs if p["booru"] == site]
    aggregates = [p for p in packs if p["booru"] is None]
    require(len(named) == len(aggregates) == 1, "site or aggregate pack missing or duplicated")
    old = {f["file"]: f for f in named[0]["files"]}
    require(len(old) == len(named[0]["files"]) <= MAX_FILES, "invalid published pack size")
    aggregate_site = [f for f in aggregates[0]["files"] if f["file"].startswith(f"v2-{site}-")]
    require(len(aggregate_site) == len(old) and {f["file"]: f for f in aggregate_site} == old,
            "named and aggregate pack references disagree")

    root = f"submissions/{site}/"
    proposal = json_object(read(head, root + "proposal.json", 128 << 10))
    required = {"baseManifestSha256", "site", "replace", "archives"}
    require(set(proposal) in (required, required | {"baseSiteSha256"})
            and proposal["site"] == site
            and isinstance(proposal["baseManifestSha256"], str)
            and SHA.fullmatch(proposal["baseManifestSha256"]),
            "proposal fields invalid")
    if "baseSiteSha256" in proposal:
        require(proposal["baseSiteSha256"] == site_digest(old),
                "published site pack changed; sync and export again")
    else:
        require(proposal["baseManifestSha256"] == sha(manifest_bytes),
                "base manifest changed; sync and export again")
    replace, new = proposal["replace"], proposal["archives"]
    require(isinstance(replace, list) and isinstance(new, list) and 0 < len(new) <= MAX_FILES
            and len(replace) <= len(old), "invalid proposal file count")
    for name in replace + new:
        archive_name(site, name)
    drops, adds = set(replace), set(new)
    require(len(drops) == len(replace) and len(adds) == len(new)
            and drops <= old.keys() and not adds.intersection(old), "duplicate or unknown archive reference")
    require(len(old) - len(drops) + len(adds) <= MAX_FILES, "result exceeds site file count limit")

    before = candidate_posts = 0
    site_tags = 0
    # MD5 uniqueness is also disk-backed; flush after each bounded shard.
    hashes = set()
    posts_without_md5 = 0
    media = media_counts()

    def collect_media(kind):
        media[kind] += 1

    def collect_md5(md5):
        nonlocal posts_without_md5
        if md5 is None:
            posts_without_md5 += 1
        else:
            hashes.add(md5)

    def flush_hashes():
        conn.executemany("INSERT OR IGNORE INTO hashes VALUES (?)", ((md5,) for md5 in sorted(hashes)))
        hashes.clear()
        conn.commit()

    for name, info in old.items():
        payload = read(base, "booru-cache/" + name, MAX_FILE)
        require(sha(payload) == info["sha256"] == archive_name(site, name)
                and len(payload) == info["bytes"], "published archive does not match manifest")
        ids, content, tags = parse_archive(
            site, payload, strict=False, on_md5=None if name in drops else collect_md5,
            on_media=None if name in drops else collect_media,
            published_sha=info["sha256"],
        )
        if name not in drops:
            site_tags += tags
        require(len(ids) == info["posts"] and (not info.get("content") or info["content"] == content),
                "published archive post count or content digest mismatch")
        retained = name not in drops
        record_published_ids(conn, ids, retained)
        before += len(ids)
        if retained:
            candidate_posts += len(ids)
        flush_hashes()
        require(before <= MAX_ROWS, "published site exceeds shard limits")
    require(named[0]["posts"] == before, "published site post total mismatch")
    files = []
    for name in sorted(adds):
        data = read(head, root + name, MAX_FILE)
        digest = sha(data)
        require(digest == archive_name(site, name), "proposal archive digest mismatch")
        ids, content, tags = parse_archive(site, data, strict=True, on_md5=collect_md5, on_media=collect_media)
        site_tags += tags
        record_proposed_ids(conn, ids)
        candidate_posts += len(ids)
        flush_hashes()
        require(candidate_posts <= MAX_ROWS, "proposed site exceeds shard limits")
        files.append({"file": name, "bytes": len(data), "sha256": digest,
                      "posts": len(ids), "content": content})
    (missing,) = conn.execute("SELECT COUNT(*) FROM posts WHERE retained=0").fetchone()
    require(missing == 0, f"proposal loses {missing} published post IDs")
    (unique,) = conn.execute("SELECT COUNT(*) FROM hashes").fetchone()
    require(valid_media_counts(media, candidate_posts), "invalid candidate media count")
    return {"site": site, "baseManifestSha256": sha(manifest_bytes),
            "basePosts": before, "candidatePosts": candidate_posts, "candidateTags": site_tags,
            "candidateHashCounts": {"uniqueFiles": unique, "postsWithoutMd5": posts_without_md5},
            "candidateMediaCounts": media,
            "replace": sorted(drops), "archives": files}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", help="trusted base commit SHA")
    parser.add_argument("head", help="candidate commit SHA")
    parser.add_argument("site")
    parser.add_argument("--action-output", action="store_true")
    args = parser.parse_args()
    try:
        require(all(re.fullmatch(r"[0-9a-f]{40}", x) for x in (args.base, args.head)),
                "expected exact SHA-1 Git commit IDs")
        report = dict(verify(args.base, args.head, args.site), base=args.base, head=args.head)
        print(json.dumps(report, indent=2))
        if args.action_output:
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                output.write("plan=" + json.dumps(report, separators=(",", ":")) + "\n")
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
        # Never print filenames or TSV values controlled by a proposal.
        print(f"Validation failed: {exc}" if type(exc) is ValueError else
              "Validation failed: malformed or unavailable input", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
