# Contribution workflow draft

Tracked in [Argonaut-Cache #2](../../issues/2) and [Argonaut #197](https://github.com/The-Nautilus-Society/Argonaut/issues/197). The private seed is in `booru-cache/`; current Argonaut clients are not using it yet.

1. **Sync.** Start with the latest published pack for the site. Import any missing archives before exporting. Keep the base manifest digest with the proposal so a stale contribution cannot overwrite a newer publication.
2. **Submit one site.** Propose new V2 archives and identify any current files they replace. Don't edit the published manifest. Contributors do not need repository write access.
3. **Validate without credentials.** Use the trusted validator to read `pack.json` and `posts.tsv` with limits on bytes, entries, rows, and execution time. Check paths, field shape, site, unique post IDs, and checksums. Don't execute archive contents. Reject session URLs and other credentials. Compare exact ID sets across all the affected shards, even if the split changes.
4. **Review and publish.** Retain every old ID or reject the proposed replacement. A larger total with one missing ID still fails. The trusted publisher rechecks the base, copies verified archives and writes the manifest last. Keep files needed by previous manifests during the compatibility window; retire only verified unreferenced files.
5. **Cut over separately.** Before updating Argonaut, confirm the intended visibility and anonymous download access to the new feed. Keep the old feed available to existing clients until the compatibility window is over.

V1 of this workflow is one trusted publisher and manual review. No shared upload key, automatic union of competing submissions, history rewrite, or second manifest source.
