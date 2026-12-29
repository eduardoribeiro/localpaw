"""The Luma Smart Litter Box (PLLB001), early beta, STATUS ONLY (LPW-219).

Ported from Petlibro Local's `luma.py` (MIT, credited in THIRD_PARTY.md), which rests on mkshb's protocol notes and
captures (firmware 1.0.21, https://github.com/mkshb/petlibro-mqtt, MIT) and was run once on a real Luma, without the
cloud: its status, a 19 s visit with a test cat and a cleaning all showed up. A real cat, a full waste bin and a fault
have not been seen. Everything here is `reported`.

STATUS ONLY ON PURPOSE. A cat can be inside this device, and one owner reported a cleaning cycle that did not stop when
obstructed. `allowed_outgoing` is the one list of what may be sent to it, enforced where a message leaves
(`Service`): nothing here sends a cleaning, leveling or emptying request, and nothing may be added there without an
owner testing it.

Only the fields in `KEEP` are kept. The Luma also sends temporary cloud-storage keys, its Wi-Fi name and camera ids,
which must never reach a reading, the panel or a log. The model is a pure state machine: messages in, readings and
finished visits and cleanings out.
"""
from __future__ import annotations

import json
import logging
import math
import os
import tempfile
import time
from statistics import median
from typing import Any

from localpaw.manufacturers.petlibro.drinks import day_bounds

log = logging.getLogger(__name__)

MODEL = "PLLB001"

KEEP = frozenset({
    "deviceExecState", "deviceAction", "devicePausedWorking", "doorState",
    "rubbishFullState", "rubbishInplaceState",
    "weightPottyPetState", "petCloseState", "aiPetState",
    "cleanModeEnable", "cleanMode", "enableSleepMode",
    "weightSensorError", "weightAbnormal", "doorMotorStuck", "cleaningInterrupted",
    "cleanPointMissing", "originPointMissing", "filterNextReplacementTimestamp",
})
FAULTS = ("weightSensorError", "doorMotorStuck", "cleanPointMissing", "originPointMissing")

FULL_PUSH_MIN_KEYS = 50        # a full snapshot has about 120 fields, a change one to five
ACTIVITIES = ("idle", "cleaning", "leveling", "emptying", "paused", "stopping", "working")
_ACTION_ACTIVITY = {"CLEAN": "cleaning", "LEVELING": "leveling", "EMPTY": "emptying"}
_MOMENTARY_PAUSES = (8192, 256)  # it pauses itself for about 0.1 s at every start and at a motor current check
STOP_WINDOW_MS = 2000            # a stop from the app is only known from an event just after the end

MIN_VISIT_SECS = 5               # shorter: a paw, or the drum coming back
MATCH_MS = 5000                  # the Luma's own verdict belongs to a presence this close
SETTLE_MS = 30_000               # weights and findings still arrive after a visit
MIN_CAT_GRAMS = 100.0
FILTER_WARN_DAYS = 3


def allowed_outgoing(channel: str, cmd: Any) -> bool:
    """The only messages that may be sent to a Luma: ask for its state, answer its time request, and acknowledge its
    start-up. No command that makes it move is on this list, and none may be added without an owner testing it."""
    return (channel, cmd) in {("service", "ATTR_GET_SERVICE"), ("ntp", "NTP"), ("event", "DEVICE_START_EVENT")}


def _num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def activity(state: dict[str, Any]) -> str | None:
    """What it is doing, None until it has said so."""
    mode = state.get("deviceExecState")
    if not isinstance(mode, str):
        return None
    if mode in ("NORMAL", "PAUSED", "ENDING"):
        return {"NORMAL": "idle", "PAUSED": "paused", "ENDING": "stopping"}[mode]
    return _ACTION_ACTIVITY.get(state.get("deviceAction"), "working")


def waste_bin_missing(state: dict[str, Any]) -> bool | None:
    inplace = state.get("rubbishInplaceState")
    return None if not isinstance(inplace, bool) else not inplace


def waste_bin_full(state: dict[str, Any]) -> bool | None:
    """The Luma reports the bin as full while it is pulled out (`rubbishFullState` goes true the moment the bin leaves and
    false when it is back), so a missing bin is never called a full one."""
    if waste_bin_missing(state) is True:
        return False
    full = state.get("rubbishFullState")
    return full if isinstance(full, bool) else None


def fault(state: dict[str, Any]) -> bool | None:
    """True with any hardware fault, None before the first full state."""
    known = [state[k] for k in FAULTS if k in state]
    return any(bool(v) for v in known) if known else None


def filter_days(state: dict[str, Any], now: float | None = None) -> int | None:
    due = state.get("filterNextReplacementTimestamp")
    if not _num(due) or due <= 0:
        return None
    return max(0, math.ceil((due / 1000 - (time.time() if now is None else now)) / 86400))


def decode_attributes(attrs: dict[str, Any]) -> dict[str, Any]:
    """Nothing: the Luma's attribute state belongs to its `Tracker`, which sees every message and keeps only `KEEP`. This
    exists so the family has the decoder every family has, and so an attribute report can never put a field into a
    reading by another road."""
    return {}


def readings(state: dict[str, Any], now: float | None = None) -> dict[str, Any]:
    """The readings a Luma shows, from the tracker's state. A value that is not known is left out, never defaulted."""
    out: dict[str, Any] = {}
    if (doing := activity(state)) is not None:
        out["activity"] = doing
    for key, source in (("cat_inside", "weightPottyPetState"), ("cat_nearby", "petCloseState"),
                        ("auto_clean_waiting", "devicePausedWorking"), ("cleaning_interrupted", "cleaningInterrupted")):
        if isinstance(state.get(source), bool):
            out[key] = state[source]
    if isinstance(state.get("doorState"), str):
        out["door_open"] = state["doorState"].upper() == "OPEN"
    for key, value in (("waste_bin_missing", waste_bin_missing(state)), ("waste_bin_full", waste_bin_full(state)),
                       ("litter_low", state.get("luma_low_litter")), ("fault", fault(state))):
        if isinstance(value, bool):
            out[key] = value
    if (days := filter_days(state, now)) is not None:
        out["filter_days"] = days
        out["filter_due_soon"] = days <= FILTER_WARN_DAYS
    if _num(state.get("luma_last_clean")):
        out["last_clean_at"] = state["luma_last_clean"] / 1000
    visit = state.get("luma_last_visit")
    if isinstance(visit, dict) and _num(visit.get("ts")):
        out["last_visit_at"] = visit["ts"] / 1000
        if _num(visit.get("duration_secs")):
            out["last_visit_duration"] = visit["duration_secs"]
        if _num(visit.get("weight_grams")) and visit["weight_grams"] > 0:
            out["last_visit_weight"] = round(visit["weight_grams"] / 1000, 3)  # kg
        out["last_visit_findings"] = [f for f in (visit.get("findings") or []) if isinstance(f, str)][:8]
    return out


class Tracker:
    """Follows one Luma. `feed(cmd, data)` returns the visits and cleanings that are complete."""

    def __init__(self, state: dict[str, Any] | None = None) -> None:
        self.state: dict[str, Any] = {k: v for k, v in (state or {}).items() if k in KEEP or k.startswith("luma_")}
        self._presence: tuple[int, bool] | None = None   # (start ms, was it working)
        self._visits: list[dict[str, Any]] = []          # waiting for SETTLE_MS
        self._logged: list[int] = []                     # start times already reported
        self._weights: list[tuple[float, float, bool]] = []  # (ms, grams above the tare, from the scale)
        self._findings: list[tuple[float, str]] = []     # (ms, "urination" ...)
        self._cleaned: int | None = None                 # (end ms) waiting to see whether it was a stop

    def _running(self) -> bool:
        return self.state.get("deviceExecState") in ("EXEC", "PAUSED", "ENDING")

    def feed(self, cmd: Any, data: dict[str, Any]) -> list[dict[str, Any]]:
        ts = data.get("ts") if _num(data.get("ts")) else None
        if cmd in ("ATTR_PUSH_EVENT", "ATTR_GET_SERVICE"):
            self._push(data, ts)
        elif cmd == "DEVICE_EXECUTE_EVENT":
            self._execute(data, ts)
        elif cmd == "LOW_LITTER_STATE" and isinstance(data.get("currentState"), bool):
            self.state["luma_low_litter"] = data["currentState"]
        elif cmd == "AI_DETECTION_EVENTS":
            if isinstance(data.get("lowLitterStatus"), bool):
                self.state["luma_low_litter"] = data["lowLitterStatus"]
            self._detections(data, ts)
        elif cmd == "DEVICE_WEIGHT_EVENT":
            self._scale(data, ts)
        elif cmd == "PET_POTTY_EVENT":
            self._verdict(data)
        return self._complete(ts) if ts is not None else []

    # ---- operations ----------------------------------------------------------------------------------------
    def _push(self, data: dict[str, Any], ts: Any) -> None:
        full = len(data) >= FULL_PUSH_MIN_KEYS
        if full and "deviceAction" not in data:
            self.state.pop("deviceAction", None)  # left out when idle
        running = self._running()
        self.state.update({k: v for k, v in data.items() if k in KEEP})
        if not full and "weightPottyPetState" in data and ts is not None:
            self._present(data["weightPottyPetState"], ts)
        # It never announces the end of its state; the clean-up point going back to 0 is the end.
        if not full and data.get("cleanUpPoint") == 0 and running:
            self._finish(self.state.get("deviceAction"), ts)

    def _execute(self, data: dict[str, Any], ts: Any) -> None:
        raw = data.get("action")
        stop = isinstance(raw, str) and raw.startswith("STOP_")
        step = data.get("execStep")
        if step == "EXECUTE_END":
            self._finish(raw if stop else data.get("deviceAction") or raw, ts)
            return
        if step == "EXECUTE_SUSPEND" and data.get("errorCode") in _MOMENTARY_PAUSES:
            return
        if isinstance(data.get("deviceExecState"), str):
            self.state["deviceExecState"] = data["deviceExecState"]
        if isinstance(data.get("deviceAction"), str):
            self.state["deviceAction"] = data["deviceAction"]

    def _finish(self, action: Any, ts: Any) -> None:
        before = self.state.get("deviceExecState")
        self.state["deviceExecState"] = "NORMAL"
        self.state.pop("deviceAction", None)
        if isinstance(action, str) and action.startswith("STOP_"):
            if self._cleaned is not None and ts is not None and ts - self._cleaned < STOP_WINDOW_MS:
                self._cleaned = None  # it was stopped, so it is not a cleaning
        elif action == "CLEAN" and before in ("EXEC", "PAUSED") and ts is not None:
            self._cleaned = int(ts)

    # ---- visits --------------------------------------------------------------------------------------------
    def _present(self, present: Any, ts: Any) -> None:
        if present is True:
            if self._presence is None:
                self._presence = (int(ts), self._running())
        elif present is False and self._presence is not None:
            start, busy = self._presence
            self._presence = None
            if not busy and not self._running() and ts - start >= MIN_VISIT_SECS * 1000:
                self._add(start, int(ts), None)

    def _verdict(self, data: dict[str, Any]) -> None:
        """The Luma says which of its pets it was, around the time the cat leaves."""
        start, secs, pet = data.get("startTime"), data.get("duration"), data.get("petId")
        if _num(start) and start > 0:
            self._add(int(start), int(start + (secs if _num(secs) and secs > 0 else 0) * 1000),
                      pet if _num(pet) and pet > 0 else None, verdict=True)

    def _add(self, start: int, end: int, pet: Any, verdict: bool = False) -> None:
        for v in self._visits:
            if start <= v["end"] + MATCH_MS and end >= v["start"] - MATCH_MS:
                if verdict:  # its own figures win over ours
                    v.update(start=start, end=end, pet=pet, verdict=True)
                return
        if any(abs(start - s) <= MATCH_MS for s in self._logged):
            return
        self._visits.append({"start": start, "end": end, "pet": pet, "verdict": verdict})

    def _scale(self, data: dict[str, Any], ts: Any) -> None:
        first, tare, rows = data.get("execTime"), data.get("tareValue"), data.get("content")
        if not (_num(first) and _num(tare) and isinstance(rows, list) and rows and ts is not None):
            return
        step = (ts - first) / len(rows)
        for i, row in enumerate(rows):
            grams = row.get("weight") if isinstance(row, dict) else None
            if _num(grams) and grams - tare >= MIN_CAT_GRAMS:
                self._weights.append((first + step * (i + 1), grams - tare, True))
        del self._weights[:-400]

    def _detections(self, data: dict[str, Any], ts: Any) -> None:
        for r in data.get("results") or []:
            if not isinstance(r, dict) or ts is None:
                continue
            if _num(r.get("obsWeight")) and r["obsWeight"] >= MIN_CAT_GRAMS:
                self._weights.append((ts, r["obsWeight"], False))
            kind = r.get("type")
            if isinstance(kind, str) and kind and kind != "cat" and len(kind) <= 40:
                self._findings.append((ts, kind))
        del self._findings[:-100]
        del self._weights[:-400]

    def _complete(self, ts: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if self._cleaned is not None and ts - self._cleaned >= STOP_WINDOW_MS:
            self.state["luma_last_clean"] = int(self._cleaned)
            out.append({"type": "litter_clean", "ts": int(self._cleaned)})
            self._cleaned = None
        for v in [v for v in self._visits if ts >= v["end"] + SETTLE_MS]:
            self._visits.remove(v)
            self._logged = (self._logged + [v["start"]])[-20:]
            lo, hi = v["start"], v["end"] + MATCH_MS
            near = [w for w in self._weights if lo <= w[0] <= hi]
            grams = [w[1] for w in near if w[2]] or [w[1] for w in near]  # the scale first
            found: list[str] = []
            for at, kind in self._findings:
                if lo <= at <= hi and kind not in found:
                    found.append(kind)
            visit = {"type": "litter_visit", "ts": int(v["start"]),
                     "duration_secs": round((v["end"] - v["start"]) / 1000),
                     "weight_grams": round(median(grams)) if grams else None,
                     "luma_pet_id": v["pet"], "findings": found}
            self.state["luma_last_visit"] = {k: visit[k] for k in ("ts", "duration_secs", "weight_grams", "findings")}
            out.append(visit)
        return out


class VisitLog:
    """When each visit finished, kept (60 days, one atomic JSON file) so `visits_today` can be summed and survive a restart.
    Times are receipt-side seconds; nothing here is a verified count (see `history`)."""

    KEEP_DAYS = 60

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self._path = os.fspath(path) if path else None
        self._rows: dict[str, list[float]] = {}
        if self._path and os.path.exists(self._path):
            try:
                with open(self._path, encoding="utf-8") as fh:
                    raw = json.load(fh)
            except (OSError, ValueError):
                raw = {}
            if isinstance(raw, dict):
                for serial, rows in raw.items():
                    if isinstance(serial, str) and isinstance(rows, list):
                        self._rows[serial] = [float(r) for r in rows if _num(r)]

    def _save(self) -> None:
        if not self._path:
            return
        try:
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self._path) or ".", prefix=".petlibro_visits.")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._rows, fh, separators=(",", ":"))
            os.replace(tmp, self._path)
        except OSError:
            log.exception("Could not save the Luma visit log to %s", self._path)

    def record(self, serial: str, at: float) -> None:
        rows = self._rows.setdefault(serial, [])
        rows.append(at)
        floor = at - self.KEEP_DAYS * 86400
        self._rows[serial] = [r for r in rows if r >= floor][-2000:]
        self._save()

    def known(self, serial: str) -> bool:
        return serial in self._rows

    def figures(self, serial: str, tz: Any, now: float) -> dict[str, Any]:
        t0, t1 = day_bounds(now, tz)
        return {"visits_today": sum(1 for r in self._rows.get(serial, []) if t0 <= r < t1)}
