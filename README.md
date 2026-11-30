# StillShelf F-Droid repository

Repository address: https://kalzeos.github.io/stillshelf-fdroid/repo

Stable releases remain the default. To try preview releases, refresh the repository
and enable **Allow Beta Updates** for StillShelf in your F-Droid client. The exact
setting/location varies by client. Disabling beta updates does not downgrade an
already installed beta; a later stable with a higher version code will update it.

## Automatic updates

The publisher checks GitHub releases hourly. It includes the latest stable and,
when available, the latest prerelease targeting a newer version. No per-beta
workflow edit, new repository, application ID or signing key is needed.

- Publish from StillShelf's existing release process; mark previews as prereleases.
- Use tags such as `v0.9.4-beta.1`, `v0.9.4-beta.2`, or `v0.9.4-rc.1`.
  Beta suffixes are compared numerically, so `.10` correctly follows `.9`.
- Attach `StillShelf-<tag>-fdroid.zip`, containing exactly
  `StillShelf-<tag>-fdroid.apk`. The original v0.9.2 APK-only format remains supported.
- Keep APK version names equal to the tag without `v`, and version codes increasing.
  The beta must have a higher code than the selected stable. Future stable releases
  also need higher version codes than the betas they replace.
- Drafts are ignored. Incomplete or invalid selected assets fail without deploying.

The workflow validates APK digests, signatures, package, version and permissions,
then sets F-Droid's `CurrentVersion`/`CurrentVersionCode` to the **stable APK**.
F-Droid marks the higher-code prerelease with the **Beta** release channel.
Both v1 and v2 indexes are checked before signing material is removed and Pages is deployed.
The existing repository signing identity and stable repository URL are retained.

Publication state tracks both releases and their assets in `release-channels.json`.
A new beta therefore triggers an hourly publication even if stable is unchanged.
`release-tag.txt` continues reporting the stable tag for compatibility.

To publish immediately, run **Publish F-Droid repository** manually from `main`.
Leave `release_tag` blank to discover both channels, or specify the current stable
or beta tag; either way the publisher retains stable alongside beta.

## Validation

`python3 -m unittest discover -s tests -v` tests release selection, stable promotion,
drafts, asset changes, extraction, version ordering and index recommendations.
Every publishing run also validates the generated real indexes before deployment.
