# ADR-0020: Releases that cost a pull request nothing

Status: **proposed** (2026-12-24). Ticket LPW-209, the owner's request.

## Context

Every releasable pull request edited `addon/CHANGELOG.md` and bumped the version in three files
(`addon/config.yaml`, `addon/pyproject.toml`, `addon/localpaw/utils/const.py`), which `tests/test_version.py` makes
agree. Two things followed:

- **The PR guessed its own version.** It claimed the next number at the moment it was written, and the order the
  pull requests then merged in was not the order they were written in. Over the Petlibro work in December 2026 five
  open PRs held 3.55.1, 3.56.0, 3.56.1, 3.56.2 and 3.57.0 at once, and each merge turned the others into a conflict.
- **Every one of those conflicts was in the same four places**: the top of the changelog and the three version lines.
  They were mechanical, and resolving them was most of the work of landing a stack of PRs.

The release itself was already automatic. `publish.yml` runs on every merge to `main`; when `config.yaml` names a
version with no tag and the changelog has a non-empty section for it, it builds the three architectures, tags and
publishes. The Supervisor reads the add-on version from `config.yaml` on `main`, so the bump has to exist as a commit
there. What is wrong is only who writes it, and when.

## Decision

1. **A PR adds a changelog fragment and no version.** One file, `addon/changelog.d/<id>.<type>.md`, where `<type>` is
   `breaking`, `feature` or `fix`, holding the entry exactly as it should read in the changelog. Two PRs never touch the
   same file, so they never conflict. A PR that ships nothing (documentation, CI, tests) carries the `no-release`
   label instead. A PR may not edit `CHANGELOG.md` or a version line; a check refuses it.
2. **The next version is computed, from what is pending.** `addon/tools/release.py` reads the fragments on `main`: any
   `breaking` is a major bump, else any `feature` a minor one, else a patch. The version therefore describes what
   ships, not the order anyone thought of. Semantic versioning was already in use; this makes it mechanical.
3. **A workflow opens one Release PR.** `release-pr.yml` runs on every merge to `main`, and when fragments are pending
   rebuilds the branch `release/next` from `main`, runs `release.py apply` (writes the version in the three files,
   compiles the fragments into a `## X.Y.Z` section, deletes them) and opens or updates a single pull request,
   "Release X.Y.Z". With nothing pending it closes a stale one. A person merges it; that merge is the version bump
   `publish.yml` already recognises, so **`publish.yml` does not change**.
4. **Batched, not per merge.** Fragments accumulate until the Release PR is merged, so several PRs ship as one version,
   and the owner chooses when. A release on every merge was rejected: four merges in a row would be four releases.
5. **`tests/test_version.py` stays.** It still guards that the three files agree; only the script writes them now.

## Consequences

- No PR holds a version, so none conflicts on one. The changelog conflicts disappear with the fragment files.
- The Release PR is a review point: it shows the version and the notes before anything is published.
- The Release PR is created by a workflow, and GitHub does not start other workflows for what the default token does.
  Unless a `RELEASE_TOKEN` secret (a fine-grained token or a GitHub App's) is set, CI does not run on the Release PR.
  That is acceptable, since it changes only version lines and the changelog, but the secret is the way to have it run.
  The repository setting "Allow GitHub Actions to create and approve pull requests" must be on.
- The Windshift rule "an item goes in the release that finishes it" is unchanged; the release of an item is now known
  when the Release PR is merged rather than when the PR is.
- The pull-request check cannot tell a docs-only PR from a code one, so the author labels it. A forgotten label fails
  the check and is fixed by labelling; a forgotten fragment on a code PR fails it the same way. Nothing ships silently.
- The image for the new version is built while the Release PR is open (LPW-153). `config.yaml` on main is what Home
  Assistant reads, and it only names the version once the PR is merged, so building the image after the merge left a
  window in which an update check failed with "manifest unknown". `release-pr.yml` now builds the image from the tip of
  `release/next` and tags it `X.Y.Z`, and only that: `latest`, `dev`, the git tag and the GitHub Release stay with
  `publish.yml`, which on the merge rebuilds from the exact merged commit and re-tags `X.Y.Z`, so the early image only
  ever covers the gap. The build lives in `release-pr.yml` because a push made with the default token starts no other
  workflow. It costs a build per merge to main while a release is pending; the layer cache is shared with `publish.yml`.
- If the release script breaks, nothing ships. `publish.yml` still refuses a version with no changelog notes, so a
  half-built release fails loudly.

## Rejected

- **Compute the version in `publish.yml` and commit it back.** It would have to push to `main` from the publish job
  that holds `packages: write`, and the result would not be reviewed.
- **Conventional commit messages as the source.** PRs are squash-merged with a ticket-first title, and a fragment is
  also where the human-written notes come from, so one file does both jobs.
- **Tools such as towncrier or release-please.** Either would do, but a 100-line script with no dependencies matches
  the rest of `addon/tools/`, runs on a bare runner, and is tested here.
