# Changelog fragments

A pull request that changes what ships adds **one** file here instead of editing `CHANGELOG.md` or bumping the
version. The release picks the version (ADR-0020).

    addon/changelog.d/<id>.<type>.md        e.g.  LPW-208.feature.md

- `<id>`: the ticket (`LPW-208`), or a short word for work with none.
- `<type>`: `breaking` (a major bump), `feature` (minor) or `fix` (patch). The highest one pending sets the version.
- Content: the entry exactly as it should read in the changelog, a bullet starting `- `, wrapped as you like:

      - **Petlibro Polar: read-only support (LPW-208).** What changed, why, and what is still hardware-gated.

A pull request that ships nothing (documentation, CI, tests only) adds no fragment and carries the `no-release` label.
`python addon/tools/release.py check <file>` validates a fragment.
