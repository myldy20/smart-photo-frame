# Privacy and security

This repository is designed to stay public without publishing personal configuration.

## Never commit

- Google Photos shared-album links
- Wi-Fi SSID/password
- local server addresses that reveal private network layout, if you consider those sensitive
- `.env`, `config.h`, OAuth tokens, API keys, private photos, SQLite runtime databases or media caches

A Google Photos shared-album URL should be treated as a bearer secret: anyone with the link may be able to view the album.

The server keeps the album URL only in `/opt/photoframe/.env`. The collector deliberately does not copy that URL into the public source tree.

## Before publishing build photos or CAD

Check EXIF/GPS metadata and visible background details. Exported documentation images should preferably have location metadata stripped. CAD export headers should also be checked for author, organization, filesystem paths or other personal metadata.

The build photos currently committed under `docs/images/` were re-encoded without EXIF/GPS metadata. The published STEP sources were checked for personal author/organization data before publication.

## If a secret was ever committed

Deleting the file in a later commit does not remove it from Git history. Rotate/revoke the credential first, then rewrite repository history and force-push the cleaned history.
