"""One-time import of an old installation's data, for the move to the `localpaw` add-on.

Home Assistant keys an add-on's `/data` by its slug, so the renamed add-on starts empty and nothing
running inside the old one can reach across. The owner copies the old data to the shared folder
(`/share/localpaw-migration`, steps in docs/MIGRATION.md) and this module imports it at the first
start. It is deliberately small and careful:

- It runs only when that folder exists and `.legacy-imported` is not in `/data`, so it never repeats
  and a standalone install (no `/share`) is untouched.
- It copies a fixed list of what is user state, never options, certificates, caches, captures or the
  Supervisor's own files.
- Anything it would overwrite is first copied to `/data/pre-import/`, so an import is reversible.
- It never raises: a failure is logged and the add-on starts anyway, with the data it has.
"""
from __future__ import annotations

import logging
import shutil
from pathlib import Path

log = logging.getLogger(__name__)

SOURCE_DIR = "/share/localpaw-migration"
MARKER = ".legacy-imported"
BACKUP_DIR = "pre-import"

#: Files in the old `/data` that hold user state. The database's WAL files travel with it.
#: `bucket_aes_key.txt` is the key the devices encrypt their uploaded media with. It MUST travel: with
#: no key on disk a new random one is generated, and every file already uploaded becomes undecryptable.
#: `sidebar_offered.flag` must NOT travel: it would stop the new add-on from offering its sidebar panel.
FILES = ("devices.json", "ble_devices.json", "petkit.db", "petkit.db-wal", "petkit.db-shm",
         "settings_overrides.json", "proxy_upstream.json", "bucket_aes_key.txt")
#: Directories: pet mugshots and pet profile photos. Thumbnails, captures, device logs and certificates are rebuilt or
#: regenerated, and the media folder (`/media/petkit`) is shared by both add-ons and stays put.
DIRS = ("faces", "avatars")


def import_legacy_data(data_dir: str, source_dir: str = SOURCE_DIR) -> list[str]:
    """Copy the old installation's data in. Returns what was imported (empty if nothing to do)."""
    try:
        return _import(Path(data_dir), Path(source_dir))
    except Exception:  # noqa: BLE001 - startup must never fail on a migration problem
        log.exception("Importing the old installation's data failed; starting with what is here")
        return []


def _import(data: Path, source: Path) -> list[str]:
    if not source.is_dir() or (data / MARKER).exists():
        return []
    # A copy taken from a backup may carry the files one level down, in `data/`.
    root = source / "data" if (source / "data").is_dir() and not (source / "devices.json").exists() \
        else source
    todo = [n for n in FILES if (root / n).is_file()] + [n for n in DIRS if (root / n).is_dir()]
    if not todo:
        log.warning("%s exists but holds none of the expected files; nothing imported", source)
        return []
    backup = data / BACKUP_DIR
    for name in todo:
        target = data / name
        if target.exists():
            backup.mkdir(parents=True, exist_ok=True)
            _copy(target, backup / name)
        _copy(root / name, target)
    (data / MARKER).write_text("imported from " + str(source) + ": " + ", ".join(todo) + "\n")
    log.warning("Imported the old installation's data from %s: %s. Anything replaced is in %s. "
                "Delete %s now: it holds credentials.", source, ", ".join(todo), backup, source)
    return todo


def _copy(src: Path, dst: Path) -> None:
    if src.is_dir():
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
    else:
        shutil.copy2(src, dst)
