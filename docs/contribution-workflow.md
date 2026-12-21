# Contribution workflow draft

Tracked in [Argonaut-Cache #2](../../issues/2) and [Argonaut #197](https://github.com/The-Nautilus-Society/Argonaut/issues/197). The published V2 feed is in the flat `booru-cache/` directory. Existing Stable Argonaut releases still read the original client repository feed; do not remove or rewrite it during cutover.

1. **Sync.** Start with the latest published pack for the site. Import any missing archives before exporting. Keep the base manifest digest with the proposal so a stale contribution cannot overwrite a newer publication.
2. **Submit one site.** Propose new V2 archives and identify any current files they replace. Don't edit the published manifest. Contributors do not need repository write access.
3. **Validate without credentials.** Use the trusted validator to read `pack.json` and `posts.tsv` with limits on bytes, entries, rows, and execution time. Check paths, field shape, site, unique post IDs, and checksums. Don't execute archive contents. Reject session URLs and other credentials. Compare exact ID sets across all the affected shards, even if the split changes.
4. **Review and publish.** Retain every old ID or reject the proposed replacement. A larger total with one missing ID still fails. The trusted publisher rechecks the base, copies verified archives and writes the manifest last. Keep files needed by previous manifests during the compatibility window; retire only verified unreferenced files.
5. **Keep compatibility.** The new feed is public and can be read anonymously. Keep the old feed available to existing Argonaut clients through the compatibility window. Do not move the immutable published archives into per-site folders; current clients expect safe basenames directly under `booru-cache/`.

V1 of this workflow is one trusted publisher and manual review. No shared upload key, automatic union of competing submissions, history rewrite, or second manifest source.


## Prepare and review a contribution

Start from an exact copy of the current cache repository's manifest. Import the
latest published pack for your chosen site, then export that site in Argonaut
501 or newer. An **All cached sites** V2 export is also fine: `--site` selects only one site from it and the original export is left untouched. The export is not a proposal by itself:

```sh
python tools/prepare_contribution.py --export-dir PATH_TO_EXPORT \
  --base-manifest PATH_TO_PINNED_MANIFEST --site SITE_KEY --output NEW_STAGE_DIR
```

The tool stages only changed archives and a proposal in
`submissions/SITE_KEY/`. It does not upload anything. Copy that directory as
data to a separate contribution branch and open a contribution PR. Do not change
`booru-cache/` or merge the submission branch to publish. The current
limits are one existing site, up to 120 files and six million IDs per site,
and up to 48,000,000 compressed bytes and 500,000 rows per shard.

After this workflow is merged to main, a maintainer can run **Validate cache
contribution** from Actions on main with the PR number, its exact head SHA,
and the site key. It checks the current raw manifest digest, named and
aggregate pack references, old and new archive digests, data shape, and exact
post-ID retention across retained and replacement shards. It reads only
recognized archive members, runs no PR code, and has no write token. It prints
a verification report. Leaving **Publish** unchecked changes nothing.

After reviewing the exact proposal, run it again on main with **Publish**
checked and the same exact PR head SHA. A separate job receives write access
only after validation succeeds, rechecks the head and archive byte digests,
and appends verified archives and the regenerated manifest in one commit.
It never merges the submission or removes old files. Review the archive/metadata before enabling Publish. If future branch protection requires PRs, publication must write an approved publication PR or use an explicitly authorized bypass; the current workflow does not bypass branch rules. Keep the SHA-pinned V2 sample referenced by the workflow when retiring older packs, or deliberately replace the compatibility fixture. If main moved or a branch
rule blocks the normal push, publication fails without changing the feed.
Missing aggregate media and unique-file stats are intentionally not guessed. Review the metadata before publication: structural checks cannot
detect arbitrary sensitive text or prove an upload's provenance. If the main
manifest changes, re-sync, export, stage and validate again before publishing.
