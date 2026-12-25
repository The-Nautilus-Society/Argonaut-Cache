# Shared creator account profiles

The two public feed paths are:
- `creator_profiles.json`: combined creator-profile snapshot (new client);
- `linked_accounts.json`: the original link-only snapshot (older clients).

Both are separate from the Booru post cache, and both are replaced by one
trusted publication commit after reviewing creator-profile contributions.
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

## Contribution from the client

1. Synchronize the latest public snapshots before sharing. Review the
   IDs, queries, chosen public names and tombstones. Use only the explicit
   creator-profile contribution action (never a general local DB export).
2. The action opens a draft PR, on a branch
   `creator-links/contribution-<64 lowercase sha256>`, adding exactly
   `creator-links/contributions/<same sha256>.json`. The hash is of the exact
   uploaded JSON bytes. It cannot modify the published snapshots or code.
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
   and replaces both published files atomically in a normal fast-forward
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
  --legacy creator-links/linked_accounts.json --merge reviewed.json \
  --output /tmp/creator_profiles.json --legacy-output /tmp/linked_accounts.json
```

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
social merging. If the single compact profile JSON grows beyond the
current transport limits, add a versioned manifest and deterministic
creator-ID shards or deltas rather than inventing that complexity now.
