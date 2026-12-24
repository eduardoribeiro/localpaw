"""The icons and animations an owner saved for a One RFID's display (LPW-107).

ADAPTED FROM smcneece/petlibro-local (MIT, copyright (c) 2026 Shawn McNeece): the limits and the shapes are theirs
(`addon/app/storage.py` `save_custom_icon` and `save_custom_animation`: an icon is five rows of a 12-column grid sent
as `[0, r << 7 ..., 0]`, at most 12 of them; an animation is 1 to 140 frames of 7 ints with a speed of 1 to 10, at
most 20 of them), kept as they are because they came from a real feeder. What changed is the packaging: one JSON file
written atomically, a name that is unique across the built-in and saved ones (Home Assistant's select and the play by
name lookup both go by name), and nothing raised for a bad file. The licence text is in THIRD_PARTY.md. `reported`.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from localpaw.manufacturers.petlibro import display
from localpaw.utils.jsonio import atomic_write_text

log = logging.getLogger(__name__)

MAX_ICONS = 12
MAX_ANIMATIONS = 20
MAX_NAME = 32
ICON_ROWS = 5
ICON_COLUMNS = 12
FIRST_ICON_ID = 100


class LibraryError(ValueError):
    """A saved icon or animation the owner sent is not acceptable; the message says why."""


def _rows(raw: Any) -> list[int]:
    if not isinstance(raw, list) or len(raw) != ICON_ROWS or any(
            isinstance(r, bool) or not isinstance(r, int) or not 0 <= r < (1 << ICON_COLUMNS) for r in raw):
        raise LibraryError(f"an icon is {ICON_ROWS} rows of {ICON_COLUMNS} columns (whole numbers from 0 to "
                           f"{(1 << ICON_COLUMNS) - 1})")
    return list(raw)


class DisplayLibrary:
    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self._path = os.fspath(path) if path else None
        self.icons: list[dict[str, Any]] = []
        self.animations: list[dict[str, Any]] = []
        self._load()

    # ---- storage ------------------------------------------------------------------------------------------
    def _load(self) -> None:
        if not self._path or not os.path.exists(self._path):
            return
        try:
            with open(self._path, encoding="utf-8") as f:
                data = json.load(f)
            for item in data.get("icons", [])[:MAX_ICONS]:
                self.icons.append({"id": int(item["id"]), "name": str(item["name"])[:MAX_NAME], "rows": _rows(item["rows"])})
            for item in data.get("animations", [])[:MAX_ANIMATIONS]:
                if display.validate_frames(item["frames"]):
                    self.animations.append({"id": int(item["id"]), "name": str(item["name"])[:MAX_NAME],
                                            "interval": max(1, min(10, int(item["interval"]))), "frames": item["frames"]})
        except (OSError, ValueError, KeyError, TypeError, AttributeError, LibraryError) as exc:
            log.warning("Petlibro display library at %s could not be read (%s); starting with none", self._path, exc)
            self.icons, self.animations = [], []

    def _save(self) -> None:
        if self._path:
            atomic_write_text(self._path, json.dumps({"icons": self.icons, "animations": self.animations}))

    # ---- names ----------------------------------------------------------------------------------------------
    def _unique(self, raw: Any, taken: set[str], default: str) -> str:
        base = (str(raw or "").strip() or default)[:MAX_NAME]
        name, n = base, 1
        while name in taken:
            n += 1
            suffix = f" ({n})"
            name = base[:MAX_NAME - len(suffix)] + suffix
        return name

    def icon_names(self) -> list[str]:
        return [i["name"] for i in self.icons]

    def animation_names(self) -> list[str]:
        return [a["name"] for a in self.animations]

    def icon(self, name: str) -> dict[str, Any] | None:
        return next((i for i in self.icons if i["name"] == name), None)

    def animation(self, name: str) -> dict[str, Any] | None:
        return next((a for a in self.animations if a["name"] == name), None)

    # ---- icons ------------------------------------------------------------------------------------------------
    def save_icon(self, name: Any, rows: Any, icon_id: int | None = None) -> dict[str, Any]:
        """Create an icon, or change the one with `icon_id`. The name is made unique; at most 12 icons."""
        rows = _rows(rows)
        taken = {*display.ICON_NAMES, display.NO_ICON, *(i["name"] for i in self.icons if i["id"] != icon_id)}
        unique = self._unique(name, taken, "Icon")
        if icon_id is not None:
            found = next((i for i in self.icons if i["id"] == icon_id), None)
            if found is None:
                raise LibraryError("no such icon")
            found.update(name=unique, rows=rows)
            self._save()
            return found
        if len(self.icons) >= MAX_ICONS:
            raise LibraryError(f"at most {MAX_ICONS} saved icons: delete one first")
        entry = {"id": max((i["id"] for i in self.icons), default=FIRST_ICON_ID - 1) + 1, "name": unique, "rows": rows}
        self.icons.append(entry)
        self._save()
        return entry

    def delete_icon(self, icon_id: int) -> bool:
        kept = [i for i in self.icons if i["id"] != icon_id]
        if len(kept) == len(self.icons):
            return False
        self.icons = kept
        self._save()
        return True

    # ---- animations ---------------------------------------------------------------------------------------------
    def save_animation(self, name: Any, frames: Any, interval: Any, anim_id: int | None = None) -> dict[str, Any]:
        """Create an animation, or change the one with `anim_id`. At most 20; 1 to 140 frames of 7 ints."""
        if not display.validate_frames(frames):
            raise LibraryError(f"frames must be 1 to {display.MAX_FRAMES} lists of {display.HEIGHT} whole numbers "
                               f"below {1 << display.WIDTH}")
        speed = interval if isinstance(interval, int) and not isinstance(interval, bool) else display.DEFAULT_INTERVAL
        speed = max(1, min(10, speed))
        taken = {*display.ANIMATION_NAMES, display.NO_ANIMATION, *(a["name"] for a in self.animations if a["id"] != anim_id)}
        unique = self._unique(name, taken, "Animation")
        if anim_id is not None:
            found = next((a for a in self.animations if a["id"] == anim_id), None)
            if found is None:
                raise LibraryError("no such animation")
            found.update(name=unique, interval=speed, frames=frames)
            self._save()
            return found
        if len(self.animations) >= MAX_ANIMATIONS:
            raise LibraryError(f"at most {MAX_ANIMATIONS} saved animations: delete one first")
        entry = {"id": max((a["id"] for a in self.animations), default=0) + 1, "name": unique, "interval": speed,
                 "frames": frames}
        self.animations.append(entry)
        self._save()
        return entry

    def delete_animation(self, anim_id: int) -> bool:
        kept = [a for a in self.animations if a["id"] != anim_id]
        if len(kept) == len(self.animations):
            return False
        self.animations = kept
        self._save()
        return True
