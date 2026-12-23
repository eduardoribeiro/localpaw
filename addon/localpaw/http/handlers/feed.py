"""dev_feed_get — the feeder's scheduled meals.

A feeder dispenses on its own clock, from the schedule it fetches here; the
server is not in the loop at feeding time. So the answer must always be a
well-formed schedule — an unidentified device gets an empty-but-valid one rather
than an error, which leaves it dispensing nothing instead of retrying forever.

Everything below matches 21 real cloud responses captured from a D4SH on
2026-08-12 (proxy capture, `proxy_http.jsonl`):

* Meal times — ``t`` in ``schedule[].it[]`` — are SECONDS since local midnight
  (``n_46560`` fires at 12:56:00), not the minutes every other schedule on
  these devices counts. The ``n_`` id suffix is that same seconds value.
* ``latest[]`` lists the concrete feeds firing TODAY OR TOMORROW (local days),
  nothing further out: a Sunday meal polled on Wednesday is in ``schedule``
  but never in ``latest``. Each entry's ``t`` is a live countdown — seconds
  from now, floored, recomputed on every poll. Ids: ``s_YYYYMMDD_SSSSS`` is a
  concrete instance of a recurring meal (suffix = the meal's ``t``),
  ``d_YYYYMMDD_SSSSS`` a one-off deferred feed.
* ``nextTick`` is the countdown of the LAST ``latest`` entry — re-poll when
  the final listed feed has fired — and the constant 86340 when ``latest`` is
  empty (all five empty-schedule captures), i.e. try again in about a day.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

from aiohttp import web

from localpaw.http.handlers._common import request_device
from localpaw.utils.coerce import to_int
from localpaw.utils.const import (
    DEVICE_TYPES_FEEDER,
    DEVICE_TYPES_FEEDER_DUAL,
    DEVICE_TYPES_FEEDER_SCHEDULE_A,
)

#: What the cloud returns for ``nextTick`` when ``latest`` is empty — the
#: constant 86340 (23h59m) in every such capture, never a computed value.
_EMPTY_TICK = 86340
_EMPTY_GROUP = {"re": "1,2,3,4,5,6,7", "it": [], "itemJsonString": "[]"}

#: ``itemJsonString`` serialization matching the cloud byte-for-byte: keys in
#: alphabetical order (``a1``, ``a2``, ``id``, ``t``), no whitespace.
_ITEM_JSON = dict(separators=(",", ":"), sort_keys=True)


def _amount_fields(src: dict) -> dict:
    """The meal's dispensed amount, in whichever shape the source carries.

    A single-hopper D4H/D4H2 meal holds one ``a``; a Dual-Hopper holds
    ``a1``/``a2`` (``events/codes.py::FEED_SCHEDULE_ITEM_KEYS``). ``latest[]``
    must repeat the SAME key the firmware reads: a D4H fired from a ``latest``
    entry carrying ``a1``/``a2`` runs the feed cycle and dispenses nothing
    (``real_amount: 0, err_code: 8``, the mirror of issue #2). The two shapes
    never convert — ``a`` is the device's own unit, not the portions a hopper
    counts — so this copies the one present rather than deriving the other.
    """
    if "a" in src:
        return {"a": src["a"]}
    return {"a1": src.get("a1", 0), "a2": src.get("a2", 0)}


#: Feeders whose meals go on the WIRE as one ``a`` in tenths of a portion while
#: the stored schedule keeps ``a1`` in portions (what the panel editor shows).
#: Only the D4: real cloud capture through proxy mode, firmware 1.267
#: (upstream PR #68). The firmware divides ``a`` by the ``factor`` the signup
#: reply hands it (``payloads.D4_SIGNUP_SETTINGS``, 10), so ``a`` = portions x 10.
#: The D4H is NOT here: it STORES the raw ``a`` already
#: (``DEVICE_TYPES_FEEDER_SCHEDULE_A``), and scaling it again would multiply a
#: meal by ten.
WIRE_SCALED_AMOUNT_FEEDERS = frozenset({"d4"})
WIRE_AMOUNT_SCALE = 10

#: Most ``latest`` entries the real cloud sends a model. The D4 capture had four
#: meals a day and FIVE entries: today's and tomorrow's occurrences in time
#: order, cut off at five (one meal twice, a later one not at all). Serving a D4
#: seven or eight entries reboot-looped it every ~2 minutes. No other model's
#: count is known, so no other model is capped.
LATEST_LIMIT = {"d4": 5}


def wire_meal(item: dict, device_type: str) -> dict:
    """One meal (schedule item or ``latest`` entry) in the shape the model reads."""
    if (device_type or "").lower() not in WIRE_SCALED_AMOUNT_FEEDERS or "a1" not in item:
        return item
    out = {k: v for k, v in item.items() if k not in ("a1", "a2")}
    out["a"] = (to_int(item.get("a1"), 0) or 0) * WIRE_AMOUNT_SCALE
    return out


def hopper_redirect(device) -> str:
    """Which hopper's meals go to the other one right now: ``"1>2"``, ``"2>1"`` or ``""``.

    Only a dual-hopper feeder whose owner switched **Use the other hopper when one is empty** on
    (`local.hopperFallback`, off by default: the two hoppers often hold different food), and only
    when the hoppers' own readings say exactly one is empty (`food1`/`food2`, 0 = empty on both the
    D4S and the D4SH) and the other is not. An unknown reading never redirects.
    """
    if (device.device_type or "").lower() not in DEVICE_TYPES_FEEDER_DUAL:
        return ""
    if not (device.config.get("local") or {}).get("hopperFallback"):
        return ""
    one, two = to_int(device.state.get("food1"), None), to_int(device.state.get("food2"), None)
    if one is None or two is None:
        return ""
    if one == 0 and two > 0:
        return "1>2"
    if two == 0 and one > 0:
        return "2>1"
    return ""


def redirect_meal(item: dict, redirect: str) -> dict:
    """One meal with the empty hopper's portions moved onto the other (the stored one is untouched)."""
    if not redirect or "a1" not in item:
        return item
    src, dst = ("a1", "a2") if redirect == "1>2" else ("a2", "a1")
    moved = to_int(item.get(src), 0) or 0
    if not moved:
        return item
    out = dict(item)
    out[src] = 0
    out[dst] = (to_int(item.get(dst), 0) or 0) + moved
    return out


def wire_feed(groups: list, latest: list, device_type: str, *,
              item_json: bool, redirect: str = "") -> tuple[list, list]:
    """Schedule groups and ``latest`` as this model expects them on the wire.

    The stored schedule keeps ``a1``/``a2`` for every ``a1`` model; only what is
    sent differs. ``item_json`` rebuilds ``itemJsonString`` from the converted
    items (``dev_feed_get`` carries it, the ``property.set`` push does not).
    """
    dtype = (device_type or "").lower()
    if redirect:
        groups = [({**g, "it": [redirect_meal(i, redirect) for i in g.get("it") or []],
                    **({"itemJsonString": json.dumps(
                        [redirect_meal(i, redirect) for i in g.get("it") or []], **_ITEM_JSON)}
                       if item_json else {})} if "it" in g else g) for g in groups]
        latest = [redirect_meal(i, redirect) for i in latest]
    limit = LATEST_LIMIT.get(dtype)
    if limit is not None:
        latest = sorted(latest, key=lambda x: x.get("t", 0))[:limit]
    if dtype not in WIRE_SCALED_AMOUNT_FEEDERS:
        return groups, latest
    out_groups = []
    for g in groups:
        g2 = dict(g)
        if "it" in g:
            g2["it"] = [wire_meal(i, dtype) for i in g.get("it") or []]
            if item_json:
                g2["itemJsonString"] = json.dumps(g2["it"], **_ITEM_JSON)
            else:
                g2.pop("itemJsonString", None)
        out_groups.append(g2)
    return out_groups, [wire_meal(i, dtype) for i in latest]



# --- the schedule as Home Assistant's text entity shows it ---------------------------------
#
# HA caps an MQTT text entity at 255 characters and, past that, drops the state to "unknown"
# and logs a warning on every publish. The stored schedule carries each group twice (`it` and
# its `itemJsonString`, rebuilt from `it` on every serve) plus bookkeeping (`v`, `deferred`)
# nobody edits from HA, so it is never shown as stored. Adapted from upstream petkit-local
# PRs #69 and #77 (the compact `HH:MM=portions` form and the `re`/`it`-only JSON view).

_DAILY = "1,2,3,4,5,6,7"
#: The HA text entity's hard limit (``ha/discovery.py`` pins ``max`` to it).
HA_TEXT_LIMIT = 255


def is_portion_feeder(device_type: str) -> bool:
    """A single-hopper feeder that STORES `a1` in portions: the ones a daily
    ``HH:MM=portions`` line can say. Dual hoppers carry two amounts per meal and the D4H
    stores its own raw `a`, so neither fits that form."""
    t = (device_type or "").lower()
    return (t in DEVICE_TYPES_FEEDER and t not in DEVICE_TYPES_FEEDER_DUAL
            and t not in DEVICE_TYPES_FEEDER_SCHEDULE_A)


def is_dual_feeder(device_type: str) -> bool:
    """A dual-hopper feeder: a meal carries a portion for each hopper (`a1` and `a2`)."""
    return (device_type or "").lower() in DEVICE_TYPES_FEEDER_DUAL


def compact_feed(feed: Any, dual: bool = False) -> str | None:
    """A daily schedule as ``"05:00=1, 12:00=2"``, or for a dual hopper ``"05:00=1/0, 12:00=0/2"``
    (hopper 1 / hopper 2); ``"none"`` when empty. None when it is not one every-day group of plain
    meals, which this form cannot say."""
    groups = [g for g in ((feed.get("schedule") or []) if isinstance(feed, dict) else [])
              if isinstance(g, dict) and g.get("it")]
    if not groups:
        return "none"
    if len(groups) != 1 or sorted(str(groups[0].get("re", "")).split(",")) != _DAILY.split(","):
        return None
    meals = []
    for item in groups[0]["it"]:
        t = to_int(item.get("t"), None)
        a1, a2 = to_int(item.get("a1"), 0) or 0, to_int(item.get("a2"), 0) or 0
        if t is None or not 0 <= t < 86400 or "a" in item or (a2 and not dual):
            return None
        meals.append((t, a1, a2))
    clock = lambda t: f"{t // 3600:02d}:{t % 3600 // 60:02d}"  # noqa: E731
    if dual:
        return ", ".join(f"{clock(t)}={a1}/{a2}" for t, a1, a2 in sorted(meals))
    return ", ".join(f"{clock(t)}={a1}" for t, a1, _ in sorted(meals))


def parse_compact_feed(text: Any, dual: bool = False) -> dict | None:
    """Inverse of `compact_feed`. ``none`` clears every meal. A single hopper's bare ``HH:MM`` is
    one portion; a dual hopper must say both (``HH:MM=1/0``), since which hopper a lone number
    meant would be a guess. None for anything malformed, a blank string included, so an empty save
    cannot wipe the schedule by accident."""
    text = str(text or "").strip()
    if not text:
        return None
    meals: dict[int, tuple[int, int]] = {}
    if text.lower() != "none":
        pattern = r"(\d{1,2}):(\d{2})=(\d{1,3})/(\d{1,3})" if dual else r"(\d{1,2}):(\d{2})(?:=(\d{1,3}))?"
        for tok in re.split(r"[,;\s]+", text):
            if not tok:
                continue
            m = re.fullmatch(pattern, tok)
            if not m:
                return None
            h, mi = int(m.group(1)), int(m.group(2))
            if dual:
                a1, a2 = int(m.group(3)), int(m.group(4))
            else:
                a1, a2 = int(m.group(3)) if m.group(3) else 1, 0
            if h > 23 or mi > 59 or not (0 <= a1 <= 255 and 0 <= a2 <= 255) or a1 + a2 < 1:
                return None
            meals[h * 3600 + mi * 60] = (a1, a2)
    items = [{"id": f"n_{t}", "t": t, "a1": a1, "a2": a2} for t, (a1, a2) in sorted(meals.items())]
    return {"v": 2, "schedule": [{"re": _DAILY, "it": items,
                                  "itemJsonString": json.dumps(items, **_ITEM_JSON)}]}


#: Shown when the schedule cannot be said in 255 characters: never an empty one it does not have.
TOO_LONG_NOTE = "too long to show here - edit the schedule in the panel"


def feed_schedule_text(feed: Any, device_type: str) -> str:
    """The value of the feeding-schedule text entity, always within `HA_TEXT_LIMIT`.

    A compact line where the model allows it (a single hopper, or a dual hopper's ``a1/a2``);
    otherwise the `re`/`it`-only JSON. If even that is too long, a note says so: cutting groups
    off would publish a schedule that is not the one the feeder runs, an empty one included.
    """
    if is_portion_feeder(device_type) or is_dual_feeder(device_type):
        line = compact_feed(feed, dual=is_dual_feeder(device_type))
        if line is not None and len(line) <= HA_TEXT_LIMIT:
            return line
    if not isinstance(feed, dict):
        return json.dumps(feed, separators=(",", ":"))
    groups = [{"re": g.get("re", ""), "it": g.get("it", [])}
              for g in feed.get("schedule") or [] if isinstance(g, dict)]
    text = json.dumps({"schedule": groups}, separators=(",", ":"))
    return text if len(text) <= HA_TEXT_LIMIT else TOO_LONG_NOTE


def _local_midnight(now: float, day_offset: int) -> float:
    """Local midnight ``day_offset`` days after the day containing ``now``.

    Re-localized through ``mktime`` rather than ``+ 86400`` — DST makes days
    23 and 25 hours long.
    """
    lt = time.localtime(now)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + day_offset,
                        0, 0, 0, 0, 0, -1))


def migrate_minute_schedule(feed: dict) -> bool:
    """One-time repair of a schedule saved by the 2.0.0/2.0.1 panel.

    That editor stored meal ``t`` in MINUTES since midnight; the wire unit is
    SECONDS (confirmed against the cloud 2026-08-12), so a stored 1082 had the
    device feeding at 00:18 instead of 18:02. Every value the old editor could
    produce is below 1440, so a schedule whose meals ALL are — and that no
    current save has stamped ``v: 2`` — is minute data: convert, and rewrite
    each id to the cloud's ``n_<seconds>`` scheme. A post-fix schedule whose
    meals genuinely all fall before 00:24 carries the stamp and is left alone.
    """
    if feed.get("v") == 2:
        return False
    meals = [it for g in feed.get("schedule") or [] if isinstance(g, dict)
             for it in g.get("it") or [] if isinstance(it, dict)]
    feed["v"] = 2
    if not meals or any(not isinstance(it.get("t"), int)
                        or not 0 <= it["t"] < 1440 for it in meals):
        return False
    for it in meals:
        it["t"] *= 60
        it["id"] = f"n_{it['t']}"
    for g in feed.get("schedule") or []:
        if isinstance(g, dict) and "it" in g:
            g["itemJsonString"] = json.dumps(g["it"], **_ITEM_JSON)
    return True


def _build_latest(feed: dict, now: float) -> list[dict]:
    """Compute ``latest[]``: every feed firing today or tomorrow, local days.

    Both kinds land here — ``s_`` instances of recurring meals and ``d_``
    deferred feeds — sorted by countdown. ``t`` is ``floor(fire - now)``,
    which is why the cloud's countdowns keep landing on :59. Each entry carries
    the amount forward in the source meal's own shape (``_amount_fields``): ``a``
    for a single-hopper D4H, ``a1``/``a2`` for a Dual-Hopper. The firmware fires
    from ``latest``, so getting that key wrong is a feed that dispenses nothing.

    The two-day window is what 21 captures show: meals four days out never
    appeared, a deferred feed 27 hours out (tomorrow evening) always did. A
    recurring meal can therefore appear twice, once per day, when both days
    match its weekdays — no capture contradicts it and the device re-polls
    after the last entry anyway (``nextTick``).

    Expired deferred feeds are pruned from ``feed`` as a side effect.
    """
    result = []
    cutoff = _local_midnight(now, 2)  # end of tomorrow

    for day_offset in (0, 1):
        day_start = _local_midnight(now, day_offset)
        # PetKit weekday: Sunday=1 .. Saturday=7; tm_wday: Monday=0.
        pk_wd = (time.localtime(day_start + 43200).tm_wday + 2) % 7 or 7
        date_str = time.strftime("%Y%m%d", time.localtime(day_start + 43200))
        for group in feed.get("schedule") or []:
            days = str(group.get("re", "")).split(",")
            if str(pk_wd) not in (d.strip() for d in days):
                continue
            for item in group.get("it") or []:
                t_secs = item.get("t", 0)
                fire = day_start + t_secs
                if not now < fire < cutoff:
                    continue
                result.append({
                    "id": f"s_{date_str}_{t_secs}",
                    "t": int(fire - now),
                    **_amount_fields(item),
                })

    deferred = feed.get("deferred") or []
    remaining = []
    for d in deferred:
        fire_at = d.get("fire_at", 0)
        if fire_at <= now:
            continue
        remaining.append(d)
        if fire_at >= cutoff:
            continue  # kept for later, but not today-or-tomorrow yet
        result.append({
            "id": d.get("id", ""),
            "t": int(fire_at - now),
            **_amount_fields(d),
        })
    if len(remaining) != len(deferred):
        feed["deferred"] = remaining

    result.sort(key=lambda x: x["t"])
    return result


def _compute_next_tick(latest: list[dict]) -> int:
    """The cloud's rule, exact in all 21 captures: the LAST countdown, or the
    86340 constant when nothing is coming up."""
    if not latest:
        return _EMPTY_TICK
    return max(entry["t"] for entry in latest)


async def handle_feed_get(request: web.Request) -> web.Response:
    """Return the device's stored feeding schedule with live countdowns.

    Returns:
        ``{"result": {"schedule": [...], "nextTick": N, "latest": [...]}}``.
        Structure matches the real cloud's response 1:1.
    """
    device = request_device(request)

    if not device or not device.config.get("feed_schedule"):
        return web.json_response({
            "result": {
                "schedule": [_EMPTY_GROUP],
                "nextTick": _EMPTY_TICK,
                "latest": [],
            }
        })

    feed = device.config["feed_schedule"]
    # When the device last took the schedule, for the panel's badge (`devices/defaults.py`). Kept
    # in memory until the next registry save: a poll must not write the disk.
    device.config["feed_served_at"] = time.time()
    if not isinstance(feed, dict):
        return web.json_response({"result": feed})

    if migrate_minute_schedule(feed):
        request.app["registry"].save()

    now = time.time()
    latest = _build_latest(feed, now)

    for group in feed.get("schedule", []):
        if "it" in group:
            group["itemJsonString"] = json.dumps(group["it"], **_ITEM_JSON)

    # Stored form -> this model's wire form. The stored schedule is untouched.
    groups, latest = wire_feed(feed.get("schedule", [_EMPTY_GROUP]), latest,
                               device.device_type, item_json=True,
                               redirect=hopper_redirect(device))
    return web.json_response({
        "result": {
            "schedule": groups,
            "nextTick": _compute_next_tick(latest),
            "latest": latest,
        }
    })
