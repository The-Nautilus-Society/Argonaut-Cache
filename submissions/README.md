# Submit an Argonaut cache update

Submit **one site per pull request**. Stage the proposal on your own branch or fork, not on `main`. Use the exact site key from the manifest, such as `danbooru`.

```text
submissions/
└── <site>/
    ├── proposal.json
    └── v2-<site>-<archive-sha256>.7z
```

1. Save the exact current [published V2 manifest](../booru-cache/manifest-v2.json) as a separate file. In Argonaut, sync that site's published archives before exporting. If the feed changes before review, sync again and make a fresh proposal.
2. Export to a local folder. Once the staging helper is available in this repo, run the command below from the repo root. It checks the export and copies the changed archives into a **new** staging directory. It does not upload anything.
3. Copy the generated `submissions/<site>/` folder to your branch or fork and open a PR against this repo's `main`. Include only the generated proposal and its new `.7z` files. If using the GitHub web uploader, GitHub limits it to 25 MiB per file; use a normal Git push for larger archives.
4. The client’s draft PRs from trusted, same-repository proposal branches are picked up by the scheduled validator every five minutes (GitHub schedules may be delayed), then validated and published automatically. Fork and other manual proposals wait for maintainer review. **Do not merge a submission PR into the live feed**; the workflow publishes verified archives and the regenerated manifest separately. Do not edit `booru-cache/manifest-v2.json` or delete any published archive yourself.

```sh
python tools/prepare_contribution.py --export-dir <export-folder> --base-manifest <saved-published-manifest.json> --site <site> --output <new-staging-folder>
```

Use Argonaut's V2 export, not a database backup or a manually assembled archive. Don't include original media, thumbnails, settings, credentials, or private links. See [the contribution workflow](../docs/contribution-workflow.md) for review and publication details.
