"""The release script: the next version comes from the pending changelog fragments (ADR-0020)."""
import importlib.util
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "release_tool", Path(__file__).resolve().parent.parent / "tools" / "release.py")
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)

CONFIG = 'name: LocalPaw\nversion: "3.57.0"\nimage: "ghcr.io/x/localpaw"\n'
PYPROJECT = '[project]\nname = "x"\nversion = "3.57.0"\ntarget-version = "py311"\n'
CONST = '"""const"""\nVERSION = "3.57.0"\nOTHER = "3.57.0"\n'
CHANGELOG = "# Changelog\n\n## 3.57.0\n\n- **Old.** Text.\n"


@pytest.fixture
def tree(tmp_path, monkeypatch):
    addon = tmp_path / "addon"
    (addon / "localpaw" / "utils").mkdir(parents=True)
    (addon / "changelog.d").mkdir()
    (addon / "config.yaml").write_text(CONFIG)
    (addon / "pyproject.toml").write_text(PYPROJECT)
    (addon / "localpaw" / "utils" / "const.py").write_text(CONST)
    (addon / "CHANGELOG.md").write_text(CHANGELOG)
    monkeypatch.setattr(release, "ADDON", addon)
    monkeypatch.setattr(release, "FRAGMENTS", addon / "changelog.d")
    monkeypatch.setattr(release, "CHANGELOG", addon / "CHANGELOG.md")
    patterns = [pattern for _, pattern in release.VERSION_FILES]
    monkeypatch.setattr(release, "VERSION_FILES", tuple(zip(
        (addon / "config.yaml", addon / "pyproject.toml", addon / "localpaw" / "utils" / "const.py"), patterns,
        strict=True)))
    return addon


def fragment(tree, name, text="- **A change.** What it does.\n"):
    (tree / "changelog.d" / name).write_text(text)


def test_a_fragment_is_named_for_its_type_and_is_a_changelog_bullet():
    ok = "- **Thing (LPW-1).** Text.\n"
    assert release.check_text("LPW-1.feature.md", ok) is None
    assert release.check_text("LPW-1.fix.md", ok) is None and release.check_text("x.breaking.md", ok) is None
    for name in ("LPW-1.md", "LPW-1.feat.md", "LPW-1.fix.txt", ".fix.md", "LPW-1.Fix.md"):
        assert "named" in release.check_text(name, ok), name
    assert "empty" in release.check_text("a.fix.md", "  \n")
    assert "'- '" in release.check_text("a.fix.md", "Just prose.")
    assert "headings" in release.check_text("a.fix.md", "- ok\n## 9.9.9\n")


def test_the_biggest_pending_type_sets_the_version():
    assert release.bump("3.57.0", {"fix"}) == "3.57.1"
    assert release.bump("3.57.4", {"fix", "feature"}) == "3.58.0"
    assert release.bump("3.57.4", {"fix", "feature", "breaking"}) == "4.0.0"
    with pytest.raises(release.ReleaseError):
        release.bump("3.57.0", set())


def test_nothing_pending_means_no_release(tree):
    assert release.plan() == {}
    fragment(tree, "README.md", "# not a fragment\n")
    assert release.plan() == {}, "the README is not a fragment"
    with pytest.raises(release.ReleaseError, match="nothing to release"):
        release.apply()


def test_a_plan_names_the_next_version_and_its_fragments(tree):
    fragment(tree, "LPW-2.fix.md")
    fragment(tree, "LPW-1.feature.md")
    assert release.plan() == {"current": "3.57.0", "next": "3.58.0", "bump": "feature",
                              "fragments": ["LPW-1.feature.md", "LPW-2.fix.md"]}


def test_apply_writes_all_three_files_the_changelog_and_removes_the_fragments(tree):
    fragment(tree, "LPW-3.fix.md", "- **Fixed.** A fix\n  wrapped.\n")
    fragment(tree, "LPW-1.feature.md", "- **Added.** A feature.\n")
    fragment(tree, "LPW-9.breaking.md", "- **Broke.** On purpose.\n")
    assert release.apply()["next"] == "4.0.0"
    assert 'version: "4.0.0"' in (tree / "config.yaml").read_text()
    assert 'version = "4.0.0"' in (tree / "pyproject.toml").read_text()
    const = (tree / "localpaw" / "utils" / "const.py").read_text()
    assert 'VERSION = "4.0.0"' in const and 'OTHER = "3.57.0"' in const, "only the version line moves"
    assert 'target-version = "py311"' in (tree / "pyproject.toml").read_text()
    log = (tree / "CHANGELOG.md").read_text()
    assert log.startswith("# Changelog\n\n## 4.0.0\n\n- **Broke.**")
    assert log.index("**Broke.**") < log.index("**Added.**") < log.index("**Fixed.**") < log.index("## 3.57.0")
    assert "  wrapped." in log
    assert list((tree / "changelog.d").glob("*.md")) == []


def test_files_that_disagree_on_the_version_stop_the_release_and_change_nothing(tree):
    (tree / "config.yaml").write_text(CONFIG.replace("3.57.0", "3.56.0"))
    fragment(tree, "LPW-1.fix.md")
    with pytest.raises(release.ReleaseError, match="disagree"):
        release.apply()
    assert (tree / "changelog.d" / "LPW-1.fix.md").exists() and (tree / "CHANGELOG.md").read_text() == CHANGELOG


def test_a_bad_fragment_stops_the_release(tree):
    fragment(tree, "LPW-1.wrong.md")
    with pytest.raises(release.ReleaseError, match="named"):
        release.plan()


def test_a_version_already_in_the_changelog_is_not_written_twice(tree):
    (tree / "CHANGELOG.md").write_text("# Changelog\n\n## 3.57.1\n\n- x\n\n## 3.57.0\n\n- y\n")
    fragment(tree, "LPW-1.fix.md")
    with pytest.raises(release.ReleaseError, match="already has"):
        release.apply()


def test_the_command_line_prints_the_plan_and_checks_files(tree, capsys):
    fragment(tree, "LPW-1.fix.md")
    assert release.main(["release.py", "plan"]) == 0
    assert json.loads(capsys.readouterr().out)["next"] == "3.57.1"
    good, bad = tree / "changelog.d" / "LPW-1.fix.md", tree / "changelog.d" / "oops.md"
    bad.write_text("- x\n")
    assert release.main(["release.py", "check", str(good)]) == 0
    assert release.main(["release.py", "check", str(good), str(bad)]) == 1
    assert release.main(["release.py"]) == 2


def test_the_real_tree_is_releasable_as_it_stands():
    """Whatever fragments are pending in the repo are valid, and the three files agree."""
    real = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(real)
    from localpaw.utils.const import VERSION
    assert real.current_version() == VERSION
    real.pending()
