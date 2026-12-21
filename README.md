# Argonaut Cache

This repository stores shared Booru metadata packs for [The Argonaut](https://github.com/The-Nautilus-Society/Argonaut). The packs contain post identifiers, tags, and advertised file hashes. They do not contain the original media, anyone’s local database, or account credentials.

[`booru-cache/manifest-v2.json`](booru-cache/manifest-v2.json) lists the available packs and their SHA-256 checksums. Keep each referenced `.7z` archive in `booru-cache/` beside the manifest, with its original filename.

The current client feed stays in the [Argonaut repository](https://github.com/The-Nautilus-Society/Argonaut/tree/main/booru-cache) while this copy is verified. Contribution instructions will follow.
