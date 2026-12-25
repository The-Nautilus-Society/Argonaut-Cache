# Shared creator account links

`linked_accounts.json` is the public Argonaut account identity map, separate
from the Booru cache and its automatic contribution publisher. The client
downloads this snapshot anonymously by default. Offline clients retain their
bundled/local links.

Format 1: exactly `format: "argonaut-creator-links"`, `version: 1`,
`links` and `blacklist`. Both arrays contain canonical, sorted undirected
pairs `[service, creator_id, other_service, other_id]`. These are platform IDs
(for example Patreon user IDs), not display names, mirror-specific lookup IDs
or followed accounts. Blacklist pairs always override positive pairs, including
manual links. The client also prevents indirect regrouping of blocked pairs.

The initial snapshot is generated from the public bundled Argonaut mapping,
dropping names, origin metadata, check history and invalid IDs. It contains
no follows, credentials, local folders, settings or account names.

## Contributing

In Argonaut, open Settings → Following → Linked accounts → Export shared JSON.
Review the IDs and blacklist entries before sharing; nothing is uploaded
automatically. Submit a PR with only the merged snapshot. On a checkout of
the cache repository run:

```sh
python3 creator-links/validate.py creator-links/linked_accounts.json --merge reviewed-export.json
python3 creator-links/validate.py creator-links/linked_accounts.json
```

The merge combines both snapshots, normalizes reverse/duplicate pairs,
and removes any positive pair present in either blacklist. Validate and
review the resulting change before merging. The read-only validation Action
rejects malformed, oversized, overlapping, or noncanonical snapshots; it
never auto-publishes contributions or changes the Booru cache workflow.
