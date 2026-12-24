#!/usr/bin/env python3
"""Releases without a version in the pull request (ADR-0020).

A releasable PR adds ONE changelog fragment, `addon/changelog.d/<id>.<type>.md`, instead of editing `CHANGELOG.md` and
bumping the version in three files. This script reads the fragments pending on `main`, picks the next semantic version
from them, and writes the version files and the changelog in one go. It runs in CI (the Release PR workflow); a
person can run it too.

    release.py plan                    what the next release would be, as JSON ({} when nothing is pending)
    release.py apply                   write the version in the three files, compile the fragments, delete them
    release.py check FILE [FILE ...]   validate fragment files (the PR check); exit 1 and say why if one is wrong

Fragment types and what they do to the version: `breaking` is a major bump, `feature` a minor one, `fix` a patch. A
fragment's content is the changelog entry, written as it appears there: a bullet starting `- `, wrapped as you like.
No third-party packages: the PR check and the release run on a bare runner.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ADDON = Path(__file__).resolve().parent.parent
FRAGMENTS = ADDON / "changelog.d"
CHANGELOG = ADDON / "CHANGELOG.md"
#: (file, pattern whose group 1 is the version). Every one must hold the same version, or nothing is written.
VERSION_FILES = (
    (ADDON / "config.yaml", re.compile(r'^(version:\s*")([^"]+)(")', re.MULTILINE)),
    (ADDON / "pyproject.toml", re.compile(r'^(version\s*=\s*")([^"]+)(")', re.MULTILINE)),
    (ADDON / "localpaw" / "utils" / "const.py", re.compile(r'^(VERSION\s*=\s*")([^"]+)(")', re.MULTILINE)),
)
#: In the order they are listed in the changelog, most significant first.
TYPES = ("breaking", "feature", "fix")
NAME = re.compile(r"^(?P<id>[A-Za-z0-9][A-Za-z0-9_.-]*)\.(?P<type>breaking|feature|fix)\.md$")
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


class ReleaseError(Exception):
    """Something the person running this must fix; the message says what."""


def check_text(name: str, text: str) -> str | None:
    """Why this fragment is wrong, or None."""
    match = NAME.match(Path(name).name)
    if match is None:
        return (f"{name}: a fragment is named <id>.<type>.md with type one of {', '.join(TYPES)} "
                f"(for example LPW-208.feature.md)")
    body = text.strip()
    if not body:
        return f"{name}: the fragment is empty"
    if not body.startswith("- "):
        return f"{name}: the entry must start with '- ' (a changelog bullet), as in CHANGELOG.md"
    if re.search(r"^## ", body, re.MULTILINE):
        return f"{name}: no '## ' headings; the release writes the version heading"
    return None


def pending(directory: Path | None = None) -> list[tuple[str, str, str]]:
    """The valid fragments as (name, type, text), in changelog order. Raises `ReleaseError` for an invalid one."""
    directory = FRAGMENTS if directory is None else directory
    found: list[tuple[str, str, str]] = []
    for path in sorted(directory.glob("*.md")) if directory.is_dir() else []:
        if path.name.upper() == "README.MD":
            continue
        text = path.read_text(encoding="utf-8")
        if (problem := check_text(path.name, text)) is not None:
            raise ReleaseError(problem)
        found.append((path.name, NAME.match(path.name)["type"], text.strip()))
    return sorted(found, key=lambda f: (TYPES.index(f[1]), f[0]))


def current_version() -> str:
    versions = {}
    for path, pattern in VERSION_FILES:
        match = pattern.search(path.read_text(encoding="utf-8"))
        if match is None:
            raise ReleaseError(f"{path.relative_to(ADDON)} has no version line")
        versions[path.relative_to(ADDON).as_posix()] = match.group(2)
    if len(set(versions.values())) != 1:
        raise ReleaseError(f"the version files disagree, fix that first: {versions}")
    version = next(iter(versions.values()))
    if SEMVER.match(version) is None:
        raise ReleaseError(f"{version!r} is not MAJOR.MINOR.PATCH")
    return version


def bump(version: str, kinds: set[str]) -> str:
    major, minor, patch = (int(x) for x in SEMVER.match(version).groups())
    if "breaking" in kinds:
        return f"{major + 1}.0.0"
    if "feature" in kinds:
        return f"{major}.{minor + 1}.0"
    if "fix" in kinds:
        return f"{major}.{minor}.{patch + 1}"
    raise ReleaseError("nothing to release")


def plan() -> dict:
    """The next release, or `{}` when no fragment is pending."""
    fragments = pending()
    if not fragments:
        return {}
    current = current_version()
    kinds = {kind for _, kind, _ in fragments}
    return {"current": current, "next": bump(current, kinds), "bump": next(k for k in TYPES if k in kinds),
            "fragments": [name for name, _, _ in fragments]}


def render(version: str, fragments: list[tuple[str, str, str]]) -> str:
    return f"## {version}\n\n" + "\n".join(text for _, _, text in fragments) + "\n\n"


def apply() -> dict:
    """Write the next version into the three files and the changelog, then delete the fragments."""
    release = plan()
    if not release:
        raise ReleaseError("no changelog fragment is pending, so there is nothing to release")
    fragments = pending()
    new = release["next"]
    head = CHANGELOG.read_text(encoding="utf-8")
    marker = "# Changelog\n\n"
    if not head.startswith(marker):
        raise ReleaseError("CHANGELOG.md must start with '# Changelog' and a blank line")
    if re.search(rf"^## {re.escape(new)}\b", head, re.MULTILINE):
        raise ReleaseError(f"CHANGELOG.md already has a {new} section")
    CHANGELOG.write_text(marker + render(new, fragments) + head[len(marker):], encoding="utf-8")
    for path, pattern in VERSION_FILES:
        text = path.read_text(encoding="utf-8")
        path.write_text(pattern.sub(lambda m: f"{m.group(1)}{new}{m.group(3)}", text, count=1), encoding="utf-8")
    for name, _, _ in fragments:
        (FRAGMENTS / name).unlink()
    return release


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else ""
    try:
        if command == "plan":
            print(json.dumps(plan()))
        elif command == "apply":
            print(json.dumps(apply()))
        elif command == "check" and len(argv) > 2:
            problems = [p for f in argv[2:] if (p := check_text(f, Path(f).read_text(encoding="utf-8"))) is not None]
            for problem in problems:
                print(f"::error::{problem}")
            return 1 if problems else 0
        else:
            print(__doc__)
            return 2
    except ReleaseError as exc:
        print(f"::error::{exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
