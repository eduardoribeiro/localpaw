"""Conservative D4S feeding history projections from persisted reports.

The device reports portions, not measured grams. `manual` is deliberately not
interpreted: the owner's manually initiated feeds also carried manual=0.
"""
from __future__ import annotations

import json
from typing import Any

from petkit_local.events import codes
from petkit_local.utils.coerce import to_float, to_int


def feeding_episode(row: dict[str, Any]) -> dict[str, Any] | None:
    """Return a durable completion projection, or None for unrelated reports."""
    if str(row.get("device_type") or "").lower() != "d4s":
        return None
    definition = codes.lookup(row.get("event_type"), "d4s")
    if not definition or definition.kind != codes.KIND_FEEDING or \
            definition.role != codes.ROLE_DONE or definition.done_word != "feeding":
        return None
    raw = row.get("content_json")
    try:
        content = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, TypeError):
        return None
    if not isinstance(content, dict):
        return None
    uid = row.get("event_uid")
    if not uid and row.get("id") is None:
        return None
    received = to_float(row.get("ts"), None)
    if received is None or received <= 0:
        return None
    occurred = to_float(content.get("completed_at", content.get("completedAt")), None)
    # Do not silently use implausible device clocks as historical dates.
    time_source = "device" if occurred is not None and 946684800 <= occurred <= 4102444800 else "receipt"
    if time_source == "receipt":
        occurred = received

    def amount(snake: str, camel: str) -> float | None:
        value = to_float(content.get(snake, content.get(camel)), None)
        return value if value is not None and value >= 0 else None

    device_id = row["device_id"]
    return {
        "key": f"{device_id}:uid:{uid}" if uid else f"{device_id}:row:{row['id']}",
        "device_id": device_id, "event_uid": uid,
        "occurred_at": occurred, "received_at": received,
        "hopper1": amount("real_amount1", "realAmount1"),
        "hopper2": amount("real_amount2", "realAmount2"),
        "result": to_int(content.get("result"), None),
        "error_code": to_int(content.get("err_code", content.get("errCode")), None),
        "origin": "unknown", "time_source": time_source,
    }
