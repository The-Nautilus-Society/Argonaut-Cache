# Shared creator account profiles

The four public feed paths are:
- `creator_profiles_v3.json`: compact creator-profile snapshot including reviewed social identifiers;
- `creator_profiles_v2.json`: compatible compact Booru-only creator-profile snapshot;
- `creator_profiles.json`: compatible expanded v1 creator-profile snapshot;
- `linked_accounts.json`: the original link-only snapshot (older clients).

The separate `site_ids.json` file is the authoritative append-only
registry of typed site keys. Each explicit positive numbered key is its stable ID.

These are separate from the Booru post cache. All four profile feeds are
replaced by one trusted publication commit after reviewing contributions;
the registry is only edited separately by a maintainer.
The v1 and v2 profile files contain identical logical Booru data and are validated
against the Booru projection of v3; older clients continue to work without
a change and older contributions never erase social mappings or tombstones.
The initial profile snapshot is lifted from the existing public link map:
no new names or queries are guessed. No follows, download history,
credentials, account secrets, local folders, or check history are included.

## Creator-profile format 1

The object has `format: "argonaut-creator-profiles"`, `version: 1`, and these
arrays of sorted, unique four-field rows:

| Field | Row |
| --- | --- |
| links | `[service, creator_id, other_service, other_id]` |
| blacklist | same shape, tombstones override positive pairs, including manual links |
| booru_queries | `[service, creator_id, booru_key, query]` |
| booru_blacklist | same shape, tombstones override matching query rows |
| display_names | `[service, creator_id, mode, value]` |

Account pairs are canonical undirected platform IDs, not display names or
mirror-specific lookup IDs. The client also prevents indirect regrouping of
blocked account pairs. Booru keys are the client's fixed built-in short IDs;
queries preserve case, collapse whitespace and cannot contain URL-like or
credential-like text. A Booru blacklist applies to the exact normalized
query row. Display names use `text` for an explicitly shared text name, or
`account` for a `service:id` reference. There is at most one preference per
creator key. If a referenced account is no longer linked, the client falls
back to the creator anchor. Older prototype profile exports with no
display_names array are read as empty. The old v1 link-only format remains
`format: "argonaut-creator-links"`, `version: 1`, `links`, `blacklist`.

## Creator-profile format 2

The compact object keeps `format: "argonaut-creator-profiles"` and uses
`version: 2`. A unique, append-only `sites` registry contains typed
site keys (for example, `booru:danbooru` or `service:patreon`). Its numeric
IDs are **1-based indices**. The authoritative `site_ids.json` registry keeps all
assigned IDs permanently in order; new IDs are appended by maintainers.
Each compact snapshot embeds a matching prefix of this authoritative
registry, which may lag behind a registry-only update until the next
publication. Clients can fetch the small registry independently.
The initial registry contains every supported built-in Booru and the
services referenced by the existing v1 feed. Always decode a contribution
against its own registry: proposal IDs are not trusted as globally
assigned numbers. Creator IDs remain strings.

| Field | Row |
| --- | --- |
| links, blacklist | `[service_id, creator_id, other_service_id, other_creator_id]` |
| queries, query_blacklist | `[service_id, creator_id, exact_query, [target_site_id, ...]]` |
| display_names | `[service_id, creator_id, mode, value]` (text value is a string; account value is `[service_id, creator_id]`) |

For example, this compact document maps the exact same query to two Boorus:

```json
{"format":"argonaut-creator-profiles","version":2,"sites":["booru:danbooru","booru:gelbooru","service:patreon"],"links":[],"blacklist":[],"queries":[[3,"123","example_artist",[1,2]]],"query_blacklist":[],"display_names":[]}
```

Query groups are sorted and unique by (decoded service key, creator ID,
normalized query); each target ID array is nonempty, numerically sorted
and unique. Other rows retain v1 ordering by decoded site keys. A creator's query
is written once per exact string, not once per Booru. Each target still
represents a separate mapping, so counts and tombstones apply to individual
targets: blocking Danbooru leaves Gelbooru's matching query intact.
Other valid service identifiers retain their existing semantics; v2 accepts
only `booru:<built-in key>` query targets. Its registry may contain unused
registered social targets from v3, whose query rows are omitted. Unknown targets,
duplicate or invalid site keys, invalid site IDs and wrong namespaces are
rejected (up to 4,096 registered keys). Registered but unused keys can
remain for stable IDs. The validator expands v2 to v1 before applying
existing canonical merging and limits, so grouping cannot bypass any
limits or blacklist. In both v1 and v2 contributions, any referenced
site without a current published ID is rejected; a contributor cannot
register a new site or reserve an ID, even if that key is included in their
own local dictionary. Unused proposal keys do not affect publication.

## Creator-profile format 3: explicit social identifiers

V3 keeps the same object layout, numeric site IDs and grouped query rows
as v2, but `version: 3` permits the following five registered social targets.
A tag/query can be shared across Booru and social targets if its exact
normalized text is identical. User-confirmed identifiers are explicit
mappings, never inferred account relationships or automatic social-site
lookups. A conservative public-data validation accepts these forms:

| Target | Canonical value |
| --- | --- |
| `social:x` | X/Twitter username, lowercase ASCII letters/digits/underscore, 1–15 characters |
| `social:bluesky` | lowercase ASCII DNS-style domain handle with at least two labels, up to 253 characters |
| `social:instagram` | lowercase ASCII letters/digits/underscore/dot, 1–30 characters, no edge or consecutive dots |
| `social:deviantart` | lowercase ASCII letters/digits/hyphen, 1–20 characters, no edge hyphens |
| `social:pixiv` | positive decimal numeric user ID as a string, up to 20 digits, no leading zeros |

Do not include `@` prefixes, raw URLs (schemes, paths, fragments), tracking
data, credentials, or arbitrary text. These conservative shapes are not
ownership verification: a user must review an explicit mapping before
contributing it. Blacklists remain exact per creator/target/identifier; a
social tombstone does not affect a Booru mapping of identical text.
The server validates v3 canonically, merges per-target rows/tombstones and
then emits the v3 snapshot, v2 and v1 Booru-only projections, and original
link-only projection atomically. Older v1/v2 exports can add mappings but
cannot delete or negate any social mapping simply by omitting it.
The initial v3 snapshot contains no guessed social identifiers.

## Contribution from the client

1. Synchronize the latest public snapshots before sharing. Review the
   IDs, queries, chosen public names and tombstones. Use only the explicit
   creator-profile contribution action (never a general local DB export).
2. The action opens a draft PR, on a branch
   `creator-links/contribution-<64 lowercase sha256>`, adding exactly
   `creator-links/contributions/<same sha256>.json`. The hash is of the exact
   uploaded JSON bytes (canonical v1, v2 or v3). It cannot modify the published snapshots or code.
3. The existing trusted main cache dispatcher notices drafts on its five-minute schedule
   or on a client notification, without enabling the restricted public
   `pull_request_target` trigger. It reads the submitted bytes at their exact
   commit, never checks out or executes contributor code, and runs the
   validator in a temporary directory.
4. Drafts submitted by the owner or current approved cache writers (effective
   Write/Admin on Argonaut-Cache, normally granted through Cache Contributors)
   proceed automatically after validation. Other same-repository drafts
   validate only and await owner review. The owner can also use Actions →
   **Validate cache contribution** → Run workflow on main, with site
   `creator-profiles`, the PR number and exact reviewed head SHA. Leave
   `publish` unchecked for validation only. Approved writer automatic name corrections
   apply when the source profile baseline is unchanged; if newer published
   names conflict, sync/review again or manually choose `prefer_proposal_names`.
5. The trusted publisher uses the existing protected cache publisher
   environment and app token. It merges current public profile and legacy
   links with the proposal, normalizes the union (blacklists always win),
   and replaces all four published files atomically in a normal fast-forward
   commit. It checks both the exact base and reviewed PR head immediately
   before publishing. If a concurrent publication changes main, re-run
   the reviewed workflow so it uses the new baseline. No raw draft is
   merged; the receipt identifies the published commit. It closes the
   unchanged PR and deletes only an unchanged, closed, same-repository
   proposal branch; a no-op contribution can still receive a receipt.

For manual offline review, the same trusted union CLI can write proposed
replacement files to a temporary directory:

```sh
python3 creator-links/profiles.py creator-links/creator_profiles.json \
  --legacy creator-links/linked_accounts.json --compact-feed creator-links/creator_profiles_v2.json \
  --social-feed creator-links/creator_profiles_v3.json --site-ids creator-links/site_ids.json \
  --merge reviewed.json --output /tmp/creator_profiles.json --legacy-output /tmp/linked_accounts.json \
  --compact-output /tmp/creator_profiles_v2.json --social-output /tmp/creator_profiles_v3.json
```

For the first seed only, the compact snapshot can be generated losslessly
from an existing valid v1 snapshot:

```sh
python3 creator-links/profiles.py creator-links/creator_profiles.json \
  --compact-output /tmp/creator_profiles_v2.json
```

After the seed, the standalone registry is authoritative. To register
an additional service or supported target, a maintainer simply appends
the typed key beneath the final entry of `creator-links/site_ids.json`,
with the next consecutive numeric key (for example, `"32": "service:newservice"`).
Use canonical decimal keys from 1 upward, with no holes or duplicates.
Do not renumber, delete or reuse existing site IDs. The original array
registry remains readable for migration; published dictionaries continue
to embed array prefixes by numeric ID.
No compact profile snapshot rewrite is required. For a new Booru, first
add the supported key to the validator, then register its `booru:<key>`
entry explicitly. A contributor cannot register a site automatically.

Validate the edit locally:

```sh
python3 creator-links/profiles.py creator-links/creator_profiles.json \
  --compact-feed creator-links/creator_profiles_v2.json --social-feed creator-links/creator_profiles_v3.json \
  --site-ids creator-links/site_ids.json
```

Main's validator checks the standalone registry against its previous
version for append-only preservation, rejects unknown or duplicate site
keys, and checks that the compact snapshot's embedded registry is a
prefix of the authoritative one, and that the v3 Booru projection agrees
with v1/v2. A subsequent normal publication uses the full authoritative
dictionary while leaving that file unchanged.

The legacy validator and its original `--merge` command still work for old
link-only exports. For a directly reviewed legacy-only change, the next
profile publication reconciles the union of both feeds, retaining all
historical tombstones. Direct replacements/withdrawals need explicit
maintainer review. Do not remove a blacklist simply to reintroduce a link.

## Later expansion

Future social-link discovery and normalization is tracked in [Argonaut #204](https://github.com/The-Nautilus-Society/Argonaut/issues/204).

Current mirror `linked_accounts` data supplies service, ID and name.
Additional social account *candidates* could come from mirror creator
profile links or structured Booru artist data (for example [Danbooru
artist URLs](https://danbooru.donmai.us/wiki_pages/help%3Aapi) via
`/artist_urls.json` after an exact artist match, and [e621
artist data](https://e621.net/help/api)). These are future discovery
sources, not automatic relationships. Keep provenance and unverified
suggestions separate until reviewed. Normalize public social identities to
typed platform keys (e.g. an X handle, a Patreon numeric ID distinct from
a vanity slug), never arbitrary raw URLs with tracking, credentials or
tokens. The current format deliberately has no social scraper or automatic
social inference; v3 only adds explicit reviewed mappings. If the single compact profile JSON grows beyond the
current transport limits, add a versioned manifest and deterministic
creator-ID shards or deltas rather than inventing that complexity now.
