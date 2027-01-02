# Argonaut Cache

Shared Booru metadata for [The Argonaut](https://github.com/The-Nautilus-Society/Argonaut): post IDs, tags, and advertised file hashes. The packs do not contain original media, local databases, or account credentials.

## Download

Start with the public [V2 manifest](booru-cache/manifest-v2.json). Its archive names, sizes, and SHA-256 checksums describe the published files in [`booru-cache/`](booru-cache/). Keep those files beside the manifest. Older Argonaut releases still read from the legacy client-repo feed.

## Hydrus URL classes

[Download the native PNG bulk import pack](hydrus-url-classes/argonaut-hydrus-url-classes.png), [all JSON classes](hydrus-url-classes/argonaut-hydrus-url-classes.json), or [individual JSON files](hydrus-url-classes/individual/). Use Hydrus's Manage URL classes import options and enable the desired URL classes in Manage downloader and URL display. These are generated display presets only; they do not include downloader parsers, media, private URLs, or account credentials. Existing downloader presets may overlap. The folder is updated automatically from verified published Argonaut packs only when the data changes.

## Contribute

Use the [submission guide](submissions/README.md). Propose one site per pull request. Don't change the live manifest or replace published archives by hand.
