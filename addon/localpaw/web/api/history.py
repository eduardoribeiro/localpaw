"""Standalone, paginated history of reports and observed readings."""
from __future__ import annotations

from aiohttp import web

from localpaw.events import decode, ingest
from localpaw.utils.coerce import to_int
from localpaw.utils.timeutil import local_day_bounds, parse_date


def _filters(query):
    """(device, start, end, error) from a history query string; `error` is set when one is malformed."""
    device = to_int(query.get("device"), None)
    start = parse_date(query.get("start")) if query.get("start") else None
    end = parse_date(query.get("end")) if query.get("end") else None
    bad = ((query.get("device") and (device is None or device <= 0)) or
           (query.get("start") and start is None) or (query.get("end") and end is None) or
           (start and end and end < start))
    return device, start, end, bool(bad)


async def api_history_types(request: web.Request) -> web.Response:
    """The record types the History page's Type picker offers for a device and date range."""
    store = request.app.get("event_store")
    if store is None:
        return web.json_response({"error": "event store not available"}, status=503)
    kind = request.match_info["kind"]
    if kind not in ("events", "readings"):
        raise web.HTTPNotFound()
    device, start, end, bad = _filters(request.query)
    if bad:
        return web.json_response({"error": "invalid history filter"}, status=400)
    pairs = await store.history_types(
        kind, device_id=device,
        start=local_day_bounds(start.isoformat())[0] if start else None,
        end=local_day_bounds(end.isoformat())[1] if end else None)
    labels: dict[str, set[str]] = {}
    for value, device_type in pairs:
        if kind == "events":
            # Per-category meaning: the same code can read differently on a litter box and a feeder.
            name = decode.event_label(value, {}, device_type) if device_type else "Event"
            labels.setdefault(value, set()).add(f"{name} ({value})")
        else:
            labels.setdefault(value, set()).add(value)
    types = sorted(({"value": value, "label": " / ".join(sorted(names))}
                    for value, names in labels.items()), key=lambda i: i["label"].lower())
    return web.json_response({"kind": kind, "types": types})


async def api_history(request: web.Request) -> web.Response:
    store = request.app.get("event_store")
    if store is None:
        return web.json_response({"error": "event store not available"}, status=503)
    kind = request.match_info["kind"]
    if kind not in ("events", "readings"):
        raise web.HTTPNotFound()
    query = request.query
    device = to_int(query.get("device"), None)
    limit = to_int(query.get("limit", "100"), None)
    offset = to_int(query.get("offset", "0"), None)
    start = parse_date(query.get("start")) if query.get("start") else None
    end = parse_date(query.get("end")) if query.get("end") else None
    if ((query.get("device") and (device is None or device <= 0)) or
            limit is None or not 1 <= limit <= 500 or offset is None or offset < 0 or
            (query.get("start") and start is None) or (query.get("end") and end is None) or
            (start and end and end < start)):
        return web.json_response({"error": "invalid history filter"}, status=400)
    start_ts = local_day_bounds(start.isoformat())[0] if start else None
    end_ts = local_day_bounds(end.isoformat())[1] if end else None
    rows = await store.query_history(kind, device_id=device, start=start_ts, end=end_ts,
                                     record_type=query.get("type"), limit=limit + 1,
                                     offset=offset)
    if kind == "events":
        for row in rows:
            device_type = row.get("device_type")
            # HTTP numeric meanings are per category. A legacy row without a
            # model must not inherit the decoder's litter-box default.
            row["label"] = (decode.event_label(row.get("event_type"), ingest.content_of_row(row),
                                               device_type) if device_type else None)
    return web.json_response({"kind": kind, "coverage": "unknown", "items": rows[:limit],
                              "limit": limit, "offset": offset,
                              "next_offset": offset + limit if len(rows) > limit else None})
