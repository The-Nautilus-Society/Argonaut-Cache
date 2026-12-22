# Contribution workflow draft

Tracked in [Argonaut-Cache #2](../../issues/2) and [Argonaut #197](https://github.com/The-Nautilus-Society/Argonaut/issues/197). The published V2 feed is in the flat `booru-cache/` directory. Existing Stable Argonaut releases still read the original client repository feed; do not remove or rewrite it during cutover.

1. **Sync.** Start with the latest published pack for the site. Import any missing archives before exporting. Keep the base site-pack digest and the manifest digest with the proposal. An unchanged site pack may be published even if another site changed; a stale same-site contribution must resync.
2. **Submit one site.** Propose new V2 archives and identify any current files they replace. Don't edit the published manifest. Contributors do not need repository write access.
3. **Validate without credentials.** Use the trusted validator to read `pack.json` and `posts.tsv` with limits on bytes, entries, rows, and execution time. Check paths, field shape, site, unique post IDs, and checksums. Don't execute archive contents. Reject session URLs and other credentials. Compare exact ID sets across all the affected shards, even if the split changes.
4. **Review and publish.** Retain every old ID or reject the proposed replacement. A larger total with one missing ID still fails. The trusted publisher rechecks the base, copies verified archives and writes the manifest last. Keep files needed by previous manifests during the compatibility window; retire only verified unreferenced files.
5. **Keep compatibility.** The new feed is public and can be read anonymously. Keep the old feed available to existing Argonaut clients through the compatibility window. Do not move the immutable published archives into per-site folders; current clients expect safe basenames directly under `booru-cache/`.

This workflow uses one trusted publisher with a manual review path for non-client proposals. No shared upload key, automatic union of competing submissions, history rewrite, or second manifest source.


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
limits are one existing site and up to 120 shards, each with up to 48,000,000 compressed bytes and 500,000 rows. Validation reads one shard at a time into a disposable disk-backed exact ID/MD5 index. There is no separate six-million-post site cap; the file, row, decompression and execution limits still apply.

### Automatic contributions

A client draft PR from a branch in this cache repository with the name
`cache-proposal/SITE_KEY/PROPOSAL_DIGEST` notifies **Dispatch pending cache contributions** through the client’s `cache-contribution-ready` repository event. The dispatcher stays active while a validator runs, selects the next eligible draft after success or failure, and stops when the queue is empty or its two-hour time limit approaches. Completion events, the five-minute schedule (subject to GitHub delays), and manual dispatch can wake it again. The active queue does not depend on GitHub delivering completion events.
No extra permissions are needed for the client token, and the public-repository
protection against pull-request-target workflows remains enabled. Creating that branch requires push access to the cache
repository, and the dispatcher and publisher both verify the PR author still has that access. Grant it only to approved contributors. Fork proposals
can still be reviewed manually; they never publish automatically.

The read-only job checks that the PR only adds a proposal and archives for one
site, then verifies against the published manifest. It checks archive
checksums, metadata shape, and exact old post-ID retention with file, row, and
time limits. It reads the proposed archive bytes as data. No submitted workflow
or code is checked out or run.

The two trusted main-branch workflows use a cache-only GitHub App with workload federation, not a shared user token or stored private key. The ordinary workflow token is read-only for contents.

On success, the publisher uses the validator's plan to append the verified
archives and a regenerated manifest in one commit. It never merges the raw
draft or removes old files. It checks the exact PR head and current feed before
pushing. Publication is serialized; GitHub can replace an older queued job with
a newer one. A stale or superseded PR must sync and submit again, and a branch
rule that blocks normal pushes fails without changing the feed. In Actions, look for the run named for the PR number and exact head. The dispatcher skips an already attempted head and waits for active validation to finish, selecting the next eligible draft when the validator completes. It waits for the dispatched run to appear before attempting another dispatch. It always reads trusted main code, never the pull request workflow or artifacts. Failed proposals remain open for review; after a verified publication the publisher closes the unchanged draft without merging it. It deletes only the same-repository client proposal branch at that exact published head; changed branches, forks, failed proposals and development branches are retained.

### Manual review and publication

Anyone with workflow run access can run **Validate cache contribution** from Actions on
`main` with the PR number, exact head SHA, and site key. Leave **Publish**
unchecked for validation only. After reviewing the exact proposal, the repository owner uses the
same inputs with **Publish** checked to publish via the same safeguards. The automatic dispatcher may publish only an eligible same-repository draft from a current writer. Raw proposals must never be merged.
Keep the SHA-pinned V2 seed shard when retiring older packs, or deliberately
replace the compatibility fixture.

Missing aggregate media and unique-file stats are intentionally not guessed. Review the metadata before publication: structural checks cannot
detect arbitrary sensitive text or prove an upload's provenance. If the proposed site pack changes, re-sync, export, stage and validate again. Legacy proposals without a site-pack digest still require the exact original manifest.
