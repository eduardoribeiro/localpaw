"""The one-time import of an old installation's data (add-on slug rename)."""
from pathlib import Path

from localpaw.main.migrate import BACKUP_DIR, MARKER, import_legacy_data


def _old(root: Path, nested=False) -> Path:
    src = root / "share"
    base = src / "data" if nested else src
    base.mkdir(parents=True)
    (base / "devices.json").write_text('{"old": 1}')
    (base / "petkit.db").write_bytes(b"db")
    (base / "faces").mkdir()
    (base / "faces" / "1.jpg").write_bytes(b"jpg")
    (base / "bucket_aes_key.txt").write_text("0123456789abcdef")
    (base / "sidebar_offered.flag").write_text("x")  # must not travel
    (base / "options.json").write_text("{}")      # Supervisor-owned: must not travel
    (base / "capture").mkdir()
    (base / "capture" / "x.jsonl").write_text("x")  # not user state
    return src


def test_imports_user_state_only_and_marks_done(tmp_path):
    src = _old(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    done = import_legacy_data(str(data), str(src))
    assert set(done) == {"devices.json", "petkit.db", "bucket_aes_key.txt", "faces"}
    assert not (data / "sidebar_offered.flag").exists()
    assert (data / "devices.json").read_text() == '{"old": 1}'
    assert (data / "faces" / "1.jpg").read_bytes() == b"jpg"
    assert not (data / "options.json").exists() and not (data / "capture").exists()
    assert (data / MARKER).exists()


def test_never_repeats(tmp_path):
    src = _old(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    import_legacy_data(str(data), str(src))
    (data / "devices.json").write_text('{"new": 2}')
    assert import_legacy_data(str(data), str(src)) == []
    assert (data / "devices.json").read_text() == '{"new": 2}'


def test_existing_files_are_kept_aside_before_being_replaced(tmp_path):
    src = _old(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    (data / "devices.json").write_text('{"fresh": true}')
    import_legacy_data(str(data), str(src))
    assert (data / BACKUP_DIR / "devices.json").read_text() == '{"fresh": true}'
    assert (data / "devices.json").read_text() == '{"old": 1}'


def test_accepts_the_layout_a_backup_extracts_to(tmp_path):
    src = _old(tmp_path, nested=True)
    data = tmp_path / "data"
    data.mkdir()
    assert "devices.json" in import_legacy_data(str(data), str(src))


def test_nothing_to_do_without_the_folder_and_never_raises(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    assert import_legacy_data(str(data), str(tmp_path / "absent")) == []
    empty = tmp_path / "empty"
    empty.mkdir()
    assert import_legacy_data(str(data), str(empty)) == []
    assert import_legacy_data(str(tmp_path / "no-such-data-dir"), str(empty)) == []
