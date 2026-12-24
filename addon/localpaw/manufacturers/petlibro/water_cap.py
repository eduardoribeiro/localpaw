"""Finished drinks from a fountain's `WATER_CAP_EVENT` stream.

ADAPTED FROM smcneece/petlibro-local (MIT, copyright (c) 2026 Shawn McNeece): `addon/app/water_cap.py` at commit
e697f6d4 (release v2026.12.5, 2026-12-22). The detection logic and every constant below are theirs, kept as they are
because they were tuned on real captures of the three fountains, which nobody here can repeat. What changed is the
packaging: LocalPaw's names and typing, `fluctuatingWeight`/`fluctuatingSeconds` kept as the keys of a drink so a
reading of their notes still maps onto ours. The licence text is in THIRD_PARTY.md.

Their account of the stream, which is `reported` and not something the firmware states:

* The RFID fountain (PLWF305, firmware 1.0.16) sends a burst about every 15 s of samples one second apart, each
  `{"weight": g, "weightPercent": n, "ts": ms, "rfid": ""}`; `rfid` is the tag of a pet near the bowl, empty
  otherwise. A drink is samples carrying a tag, then a lower steady weight.
* The Dockstream 2 Cordless (PLWF116, firmware 0.3.61) sends about 45 samples every 45 s with no `rfid` and
  `radarDetected` true while something is in front of it. The radar flickers during one drink and the weight keeps
  falling for 20 to 60 s after it goes quiet (water draining back), so a radar session only ends once the radar has been
  quiet for `RADAR_QUIET_SECS` and the weight has held still for `RADAR_STEADY_SAMPLES`. Short radar blips with no
  weight change give no drink.
* The plain Dockstream 2 (PLWF106, firmware 0.0.17) has neither, so the weight alone marks a drink: settled once
  `PLAIN_QUIET_SAMPLES` samples in a row stay within `PLAIN_QUIET_G`, a session starts at `PLAIN_START_G` off the settled
  weight and ends at the next settled stretch. A paw on the plate returns to the old weight (no drink), and evaporation
  never leaves a settled stretch.
* Weight 0 means the reservoir was lifted off, which is not a drink.

Pure: no I/O, no clock. A drink's `fluctuatingWeight` is grams on the scale, which is read as millilitres of water.
"""
from __future__ import annotations

from typing import Any

STEADY_SAMPLES = 3          # consecutive no-tag samples that count as a settled weight
STEADY_TOLERANCE_G = 2      # grams they may differ by
SESSION_TIMEOUT_SECS = 300  # give up on a session that never settles
MAX_DRINK_G = 800           # a bigger drop is a refill or a fault, not a drink
RADAR_STEADY_SAMPLES = 10   # radar fountains: a settled weight needs 10 s still (it drains slowly)
RADAR_QUIET_SECS = 45       # and the radar quiet this long, so flickers join into one drink
RADAR_MIN_DRINK_G = 3       # radar blips move the scale by a gram or two; below this is noise
PLAIN_QUIET_SAMPLES = 30    # no tag or radar: settled after 30 samples (30 s) ...
PLAIN_QUIET_G = 1           # ... within this many grams
PLAIN_START_G = 3           # a sample this far off the settled weight starts a session
PLAIN_TIMEOUT_SECS = 900    # give up on a session that never settles


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def from_weight_change(event: Any) -> dict[str, Any] | None:
    """A finished drink from a `WEIGHT_CHANGE_EVENT` (the RFID fountain's older firmware, `reported`: Petlibro Local):
    the device has already worked out the drop, how long it took and which tags were near, so nothing is tracked here.
    `None` for anything that is not a plausible drink: grams missing, not a number, or outside 0 to `MAX_DRINK_G`.
    Tags are kept only as `{"rfid": text, "count": n}` entries with a non-empty text tag."""
    if not isinstance(event, dict) or not _number(event.get("fluctuatingWeight")):
        return None
    grams = event["fluctuatingWeight"]
    if not 0 < grams <= MAX_DRINK_G:
        return None
    seconds = event.get("fluctuatingSeconds")
    tags = []
    for item in event.get("rfids") if isinstance(event.get("rfids"), list) else []:
        tag = item.get("rfid") if isinstance(item, dict) else None
        if isinstance(tag, (str, int)) and not isinstance(tag, bool) and str(tag).strip():
            count = item.get("count")
            tags.append({"rfid": str(tag).strip(), "count": count if _number(count) else 1})
    return {"fluctuatingWeight": grams, "fluctuatingSeconds": seconds if _number(seconds) else None, "rfids": tags}


def best_tag(drink: dict[str, Any]) -> str | None:
    """The tag scanned most during a drink (two pets drinking close together: the likelier drinker), or None."""
    tags = [t for t in drink.get("rfids") or [] if isinstance(t, dict) and t.get("rfid")]
    return str(max(tags, key=lambda t: t.get("count") or 0)["rfid"]) if tags else None


class Tracker:
    """One fountain's stream. Feed it each burst's `content`; it returns the drinks that finished."""

    def __init__(self) -> None:
        self.last_ts: float = 0
        self.stable: float | None = None   # last settled weight in grams
        self.session: dict[str, Any] | None = None
        self.recent: list[float] = []      # recent no-tag weights, newest last
        self.latest: dict[str, Any] | None = None  # {"weight", "percent", "ts"} of the newest sample on the scale
        self.reservoir_off = False
        self.radar_seen: bool | None = None  # radar fountains: whether the newest message saw anything
        self._quiet_ts: float | None = None  # no tag or radar: last sample of the latest settled stretch

    def _settled(self, n: int = STEADY_SAMPLES) -> float | None:
        r = self.recent[-n:]
        if len(r) < n:
            return None
        return r[-1] if max(r) - min(r) <= STEADY_TOLERANCE_G else None

    def feed(self, content: Any) -> list[dict[str, Any]]:
        """`[{"fluctuatingWeight": grams, "fluctuatingSeconds": s, "rfids": [{"rfid": tag, "count": n}]}]`."""
        drinks: list[dict[str, Any]] = []
        if not isinstance(content, list):
            return drinks
        samples = []
        for s in content:
            if not isinstance(s, dict):
                continue
            w, ts = s.get("weight"), s.get("ts")
            if not _number(w) or not _number(ts):
                continue
            tag = s.get("rfid")
            tag = str(tag).strip() if isinstance(tag, (str, int)) and not isinstance(tag, bool) else ""
            samples.append((ts, float(w), tag, s.get("weightPercent"), s.get("radarDetected") is True))
        samples.sort(key=lambda x: x[0])
        if any("radarDetected" in s for s in content if isinstance(s, dict)):
            self.radar_seen = any(r for *_, r in samples)
        plain = not any("rfid" in s or "radarDetected" in s for s in content if isinstance(s, dict))
        for ts, w, tag, pct, radar in samples:
            if ts <= self.last_ts:
                continue            # already seen (a repeated or overlapping message)
            self.last_ts = ts
            if w <= 0:
                # Reservoir lifted off: not a drink. Forget the baseline until it settles again.
                self.reservoir_off = True
                self.session = None
                self.stable = None
                self.recent = []
                self._quiet_ts = None
                continue
            if self.reservoir_off:
                self.reservoir_off = False
                self.recent = []
            self.latest = {"weight": w, "percent": pct if _number(pct) else None, "ts": ts}
            if plain:
                drink = self._feed_plain(ts, w)
                if drink:
                    drinks.append(drink)
                continue
            if tag or radar:
                self.recent = []
                if self.session is None:
                    self.session = {"tags": {}, "start": ts, "last_tag": ts, "baseline": self.stable, "radar": 0}
                if tag:
                    self.session["tags"][tag] = self.session["tags"].get(tag, 0) + 1
                else:
                    self.session["radar"] += 1
                self.session["last_tag"] = ts
                continue
            self.recent.append(w)
            self.recent = self.recent[-RADAR_STEADY_SAMPLES * 2:]
            s = self.session
            if s is not None and s["radar"] and not s["tags"]:
                # radar only: wait for the radar to stay quiet and the drain to stop
                settled = self._settled(RADAR_STEADY_SAMPLES)
                if ts - s["last_tag"] > SESSION_TIMEOUT_SECS * 1000:
                    self.session = None
                elif settled is not None and ts - s["last_tag"] >= RADAR_QUIET_SECS * 1000:
                    drink = self._finish(settled)
                    if drink and drink["fluctuatingWeight"] >= RADAR_MIN_DRINK_G:
                        drinks.append(drink)
                    self.session = None
                    self.stable = settled
                continue
            settled = self._settled()
            if s is not None:
                if ts - s["start"] > SESSION_TIMEOUT_SECS * 1000:
                    self.session = None
                elif settled is not None:
                    drink = self._finish(settled)
                    if drink:
                        drinks.append(drink)
                    self.session = None
            if settled is not None:
                self.stable = settled
        return drinks

    def _feed_plain(self, ts: float, w: float) -> dict[str, Any] | None:
        """One sample from a fountain with no tag or radar. Returns a finished drink or None."""
        self.recent = (self.recent + [w])[-PLAIN_QUIET_SAMPLES:]
        quiet = len(self.recent) == PLAIN_QUIET_SAMPLES and max(self.recent) - min(self.recent) <= PLAIN_QUIET_G
        s = self.session
        if s is None:
            if quiet:
                self.stable = sorted(self.recent)[PLAIN_QUIET_SAMPLES // 2]
                self._quiet_ts = ts
            elif self.stable is not None and abs(w - self.stable) >= PLAIN_START_G:
                start = self._quiet_ts + 1000 if self._quiet_ts else ts
                self.session = {"tags": {}, "start": start, "last_tag": ts, "baseline": self.stable, "radar": 0}
            return None
        if not quiet:
            if ts - s["start"] > PLAIN_TIMEOUT_SECS * 1000:
                self.session = None      # never settled (fountain moved, tank half on)
                self.stable = None
            return None
        settled = sorted(self.recent)[PLAIN_QUIET_SAMPLES // 2]
        end = ts - (PLAIN_QUIET_SAMPLES - 1) * 1000
        grams = round(s["baseline"] - settled)
        self.session = None
        self.stable = settled
        self._quiet_ts = ts
        if grams <= 0 or grams > MAX_DRINK_G:
            return None              # a paw or a sniff, or water poured in
        return {"fluctuatingWeight": grams,
                "fluctuatingSeconds": max(1, round((end - s["start"]) / 1000)),
                "rfids": []}

    def _finish(self, final: float) -> dict[str, Any] | None:
        s = self.session
        if s is None or s["baseline"] is None:
            return None
        grams = s["baseline"] - final
        if grams <= 0 or grams > MAX_DRINK_G:
            return None             # a refill, or noise
        # radar only: the seconds the radar saw something (gaps between flickers left out)
        secs = s["radar"] if not s["tags"] else max(1, round((s["last_tag"] - s["start"]) / 1000) + 1)
        return {
            "fluctuatingWeight": round(grams),
            "fluctuatingSeconds": secs,
            "rfids": [{"rfid": t, "count": n} for t, n in s["tags"].items()],
        }
