# Published cache hash statistics

Each site's `hashCounts` counts distinct valid MD5s and posts without a
usable MD5. The aggregate counts the union across sites: adding per-site
unique-file totals would count files on multiple sites more than once.
These numbers describe the published post metadata, not downloaded files.

Run **Recount published cache hashes** in Actions on `main` for a full
backfill. Leave **Publish** unchecked for a dry run, or check it to update
the manifest. The workflow checks each referenced archive, then writes only
the counts in one commit. The archives and the cache snapshot timestamp do
not change. A concurrent change to `main` stops publication; recount the
new tip instead.

The workflow also checks once daily at 03:17 UTC. It skips archive reads
when all counts are present, and publishes newly counted values otherwise.
A one-site contribution updates that site's counts and drops the stale
global total until the next full recount.
