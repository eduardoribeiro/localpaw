"""The panel's Petlibro endpoints (ADR-0013). Nothing here ever returns a credential.

`GET /api/petlibro` the state, `POST /api/petlibro/enrol {serial, seconds?}` opens the enrolment window for
one serial, `DELETE /api/petlibro/enrol` closes it, `POST /api/petlibro/command` switches a fountain's pump or light, `GET`/`PUT /api/petlibro/proxy` read and change proxy mode (off, observe), `POST /api/petlibro/forget {serial}` removes a device and
its learned credentials. They sit behind the panel's own authentication like every other write.
"""
from __future__ import annotations

import json

from aiohttp import web

from localpaw.manufacturers.petlibro import cards, device_settings, display, display_library, families, ha, migration, pairing, plans, protocol
from localpaw.manufacturers.petlibro.policy import DEFAULT_ENROL_SECONDS
from localpaw.utils.coerce import to_float

_DISABLED = {"enabled": False, "port": 0, "timezone": "", "listening": False, "error": "",
             "enrolment": {"open": False, "serial": "", "seconds_left": 0.0}, "devices": []}


async def _body(request: web.Request) -> dict | None:
    try:
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        return None
    return body if isinstance(body, dict) else None


async def api_petlibro(request: web.Request) -> web.Response:
    runtime = request.app.get("petlibro")
    return web.json_response(runtime.view() if runtime is not None else _DISABLED)


async def api_petlibro_pets(request: web.Request) -> web.Response:
    """`GET /api/petlibro/pets`: who drank at each RFID fountain, per tag, with the pet that owns the tag (if any)."""
    runtime = request.app.get("petlibro")
    return web.json_response(runtime.pets() if runtime is not None and runtime.enabled else _DISABLED)


async def api_petlibro_enrol(request: web.Request) -> web.Response:
    runtime = request.app.get("petlibro")
    if runtime is None or not runtime.enabled:
        return web.json_response({"error": "Petlibro is not turned on: set petlibro_enabled in the add-on's "
                                           "options, map its port, and restart"}, status=409)
    body = await _body(request)
    if body is None:
        return web.json_response({"error": "expected an object"}, status=400)
    serial = str(body.get("serial") or "").strip()
    seconds = to_float(body.get("seconds"), DEFAULT_ENROL_SECONDS) or DEFAULT_ENROL_SECONDS
    try:
        return web.json_response(runtime.enrol(serial, seconds, str(body.get("model") or "").strip()))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)


async def api_petlibro_command(request: web.Request) -> web.Response:
    """`POST /api/petlibro/command {serial, control: "pump"|"light", on: true|false}` -> the receipt; the flow
    controls (`flow_mode`, `flow_on_min`, `flow_off_min`) take `value` (a mode name, or minutes) instead of `on`, and a
    feeder's `feed_now` takes `value`, the number of portions (never retried or queued; one at a time).

    Answers 200 with the receipt whatever it says (a refusal is a `rejected` receipt, so a caller reads one
    shape); 400 only for a malformed request. Follow it at `GET /api/commands/{request_id}`.
    """
    runtime = request.app.get("petlibro")
    body = await _body(request)
    if runtime is None or not runtime.enabled:
        return web.json_response({"error": "Petlibro is not turned on"}, status=409)
    spec = families.control_named(str(body.get("control"))) if body else None
    switch = spec is not None and spec.kind == "switch"
    control = body.get("control") if body else None
    if body is None or spec is None or (switch and not isinstance(body.get("on"), bool)) \
            or (not switch and "value" not in body):
        return web.json_response({"error": "expected {serial, control, on: true|false} for a switch (pump, light) "
                                           "or {serial, control, value} for the others (flow_mode, flow_on_min, "
                                           "flow_off_min, feed_now)"}, status=400)
    try:
        return web.json_response(await runtime.command(str(body.get("serial") or "").strip(), control,
                                                       body["on"] if switch else body["value"]))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)


async def api_petlibro_plan_get(request: web.Request) -> web.Response:
    """`GET /api/petlibro/plan?serial=` -> the stored feeding plan and its next meal (nothing is sent to a device)."""
    runtime = request.app.get("petlibro")
    if runtime is None or not runtime.enabled:
        return web.json_response({"error": "Petlibro is not turned on"}, status=409)
    try:
        return web.json_response(runtime.plan(request.query.get("serial", "").strip()))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)


async def api_petlibro_plan_put(request: web.Request) -> web.Response:
    """`PUT /api/petlibro/plan {serial, meals: [{at: "HH:MM", days: [0..6], portions, enabled}]}` stores a plan.

    The times are local, in the zone `GET /api/petlibro` reports. It is stored and shown only; it is not sent to the
    feeder, which keeps running the plan it has.
    """
    runtime = request.app.get("petlibro")
    body = await _body(request)
    if runtime is None or not runtime.enabled:
        return web.json_response({"error": "Petlibro is not turned on"}, status=409)
    if body is None or "meals" not in body:
        return web.json_response({"error": "expected {serial, meals: [...]}"}, status=400)
    try:
        return web.json_response(runtime.set_plan(str(body.get("serial") or "").strip(), body["meals"]))
    except (ValueError, OSError) as exc:
        return web.json_response({"error": str(exc)}, status=400 if isinstance(exc, ValueError) else 500)


async def api_petlibro_pair_start(request: web.Request) -> web.Response:
    """`POST /api/petlibro/pair {serial, pet_id?}` starts pairing the next collar held to a One RFID feeder (early beta) and
    returns at once with the attempt (202). The feeder's other collars stop opening its lid, which the panel says first.
    `GET /api/petlibro/pair?serial=` is the state; `POST /api/petlibro/pair/cancel {serial, attempt}` cancels it while the
    feeder still waits for a collar."""
    runtime = request.app.get("petlibro")
    body = await _body(request)
    if runtime is None or not runtime.enabled:
        return web.json_response({"error": "Petlibro is not turned on"}, status=409)
    if body is None:
        return web.json_response({"error": "expected {serial, pet_id?}"}, status=400)
    try:
        return web.json_response(await runtime.pair_collar(str(body.get("serial") or "").strip(), body.get("pet_id")),
                                 status=202)
    except pairing.PairingError as exc:
        return web.json_response({"error": str(exc)}, status=exc.status)


async def api_petlibro_pair_status(request: web.Request) -> web.Response:
    runtime = request.app.get("petlibro")
    if runtime is None or not runtime.enabled:
        return web.json_response({"state": "none"})
    return web.json_response(runtime.pair_status(str(request.query.get("serial") or "").strip()))


async def api_petlibro_pair_cancel(request: web.Request) -> web.Response:
    runtime = request.app.get("petlibro")
    body = await _body(request)
    if runtime is None or not runtime.enabled or body is None:
        return web.json_response({"error": "expected {serial, attempt}"}, status=400)
    try:
        runtime.pair_cancel(str(body.get("serial") or "").strip(), body.get("attempt"))
    except pairing.PairingError as exc:
        return web.json_response({"error": str(exc)}, status=exc.status)
    return web.json_response({"ok": True})


async def api_petlibro_plan_send(request: web.Request) -> web.Response:
    """`POST /api/petlibro/plan/send {serial}` sends the stored plan to the feeder, REPLACING the plan it holds.

    An explicit act, never done as a side effect of storing. Returns the command's receipt: `acknowledged` once the
    feeder answers with code 0, after which the stored plan counts as what the feeder runs (and a clock correction
    may rely on it). Refused for a feeder that is silent or a plan with no enabled meal.
    """
    runtime = request.app.get("petlibro")
    body = await _body(request)
    if runtime is None or not runtime.enabled:
        return web.json_response({"error": "Petlibro is not turned on"}, status=409)
    if body is None:
        return web.json_response({"error": "expected {serial}"}, status=400)
    try:
        return web.json_response(await runtime.send_plan(str(body.get("serial") or "").strip()))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)


async def api_petlibro_schedules(request: web.Request) -> web.Response:
    """`POST /api/petlibro/schedules` pauses or resumes a feeder's schedules, or skips a meal's next run.

    `{serial, paused: bool}` sends the feeder an EMPTY plan (pause) or the stored plan again (resume); the stored meals
    are never changed. `{serial, skip: bool, meal?: index}` skips the next run of one meal (the next one due when `meal`
    is left out) or, with `skip: false`, takes the skip away (every meal's, or just `meal`'s). Both need a stored plan
    and a feeder that answers; a refusal leaves everything as it was. Returns the command's receipt.
    """
    runtime = request.app.get("petlibro")
    body = await _body(request)
    if runtime is None or not runtime.enabled:
        return web.json_response({"error": "Petlibro is not turned on"}, status=409)
    if body is None or ("paused" in body) == ("skip" in body):
        return web.json_response({"error": "expected {serial, paused} or {serial, skip, meal?}"}, status=400)
    serial = str(body.get("serial") or "").strip()
    flag = body.get("paused", body.get("skip"))
    meal = body.get("meal")
    if not isinstance(flag, bool) or (meal is not None and (isinstance(meal, bool) or not isinstance(meal, int))):
        return web.json_response({"error": "paused and skip are true or false, meal is a whole number"}, status=400)
    try:
        if "paused" in body:
            return web.json_response(await runtime.set_paused(serial, flag))
        return web.json_response(await runtime.set_skip(serial, flag, meal))
    except (ValueError, plans.PlanError) as exc:
        return web.json_response({"error": str(exc)}, status=400)
    except OSError as exc:
        return web.json_response({"error": f"the plan could not be saved: {exc}"}, status=500)


async def api_petlibro_cancel(request: web.Request) -> web.Response:
    runtime = request.app.get("petlibro")
    if runtime is not None:
        runtime.policy.close_enrolment()
    return web.json_response({"ok": True})


async def api_petlibro_proxy(request: web.Request) -> web.Response:
    """`GET` the proxy mode view; `PUT {mode?, host?, port?}` changes it. Panel-only: no option, no flag."""
    runtime = request.app.get("petlibro")
    if runtime is None:
        return web.json_response({"enabled": False}, status=200)
    if request.method == "GET":
        return web.json_response(runtime.proxy_view())
    body = await _body(request)
    if body is None:
        return web.json_response({"error": "expected an object"}, status=400)
    try:
        return web.json_response(await runtime.set_proxy(body.get("mode"), body.get("host"), body.get("port")))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)


async def api_petlibro_forget(request: web.Request) -> web.Response:
    runtime = request.app.get("petlibro")
    body = await _body(request)
    if runtime is None or body is None:
        return web.json_response({"error": "nothing to forget"}, status=400)
    removed = await runtime.forget_device(str(body.get("serial") or "").strip())
    return web.json_response({"ok": removed}, status=200 if removed else 404)


def _serial(runtime, raw) -> str:
    serial = str(raw or "").strip().upper()
    if not serial or not runtime.policy.is_enrolled(serial):
        raise ValueError("that device is not enrolled")
    return serial


async def api_petlibro_device_get(request: web.Request) -> web.Response:
    """`GET /api/petlibro/device?serial=` -> `{settings: {name, room, variant, grams_per_portion}, variants: [...]}`. The
    variants are the colours that have a product photo for the model."""
    runtime = request.app.get("petlibro")
    if runtime is None or not runtime.enabled:
        return web.json_response({"error": "Petlibro is not turned on"}, status=409)
    try:
        serial = _serial(runtime, request.query.get("serial"))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    model = protocol.model_for_serial(serial) or ""
    return web.json_response({"serial": serial, "settings": runtime.device_settings.get(serial),
                              "variants": cards.image_variants(model)})


async def api_petlibro_device_put(request: web.Request) -> web.Response:
    """`PUT /api/petlibro/device {serial, name?, room?, variant?, grams_per_portion?}`: display only, never sent to the
    device. A field sent as null or empty is cleared. `grams_per_portion` is the owner's own measurement of one portion;
    without it a feeder's amount is shown in portions."""
    runtime = request.app.get("petlibro")
    body = await _body(request)
    if runtime is None or not runtime.enabled:
        return web.json_response({"error": "Petlibro is not turned on"}, status=409)
    if body is None:
        return web.json_response({"error": "expected an object"}, status=400)
    try:
        serial = _serial(runtime, body.get("serial"))
        saved = runtime.device_settings.update(serial, {k: v for k, v in body.items() if k != "serial"})
    except (ValueError, device_settings.SettingsError) as exc:
        return web.json_response({"error": str(exc)}, status=400)
    return web.json_response({"serial": serial, "settings": saved})


def _library(request: web.Request):
    runtime = request.app.get("petlibro")
    return runtime.display_library if runtime is not None and runtime.enabled else None


async def api_petlibro_display(request: web.Request) -> web.Response:
    """`GET /api/petlibro/display`: the owner's saved icons and animations, and the names of the built-in ones. An
    icon is `{id, name, rows}` (5 rows of 12 columns), an animation `{id, name, interval, frames}`."""
    lib = _library(request)
    if lib is None:
        return web.json_response({"icons": [], "animations": [], "builtin_icons": [], "builtin_animations": []})
    return web.json_response({"icons": lib.icons, "animations": lib.animations, "builtin_icons": list(display.ICON_NAMES),
                              "builtin_animations": list(display.ANIMATION_NAMES)})


async def api_petlibro_display_save(request: web.Request) -> web.Response:
    """`POST /api/petlibro/display {kind: "icon"|"animation", name, rows | frames, interval?, id?}` saves one (with `id`
    it changes that one). The name is made unique among the built-in and saved ones; Home Assistant's selects follow
    within half a minute."""
    lib = _library(request)
    body = await _body(request)
    if lib is None or body is None:
        return web.json_response({"error": "Petlibro is not turned on, or the body is not an object"}, status=409 if lib is None else 400)
    ident = body.get("id")
    ident = ident if isinstance(ident, int) and not isinstance(ident, bool) else None
    try:
        if body.get("kind") == "icon":
            return web.json_response(lib.save_icon(body.get("name"), body.get("rows"), ident))
        if body.get("kind") == "animation":
            return web.json_response(lib.save_animation(body.get("name"), body.get("frames"), body.get("interval"), ident))
    except display_library.LibraryError as exc:
        return web.json_response({"error": str(exc)}, status=409 if "at most" in str(exc) else 400)
    return web.json_response({"error": "kind is icon or animation"}, status=400)


async def api_petlibro_display_delete(request: web.Request) -> web.Response:
    """`DELETE /api/petlibro/display {kind, id}`."""
    lib = _library(request)
    body = await _body(request)
    if lib is None or body is None or not isinstance(body.get("id"), int) or isinstance(body.get("id"), bool):
        return web.json_response({"error": "nothing to delete"}, status=400)
    done = lib.delete_icon(body["id"]) if body.get("kind") == "icon" else \
        lib.delete_animation(body["id"]) if body.get("kind") == "animation" else None
    if done is None:
        return web.json_response({"error": "kind is icon or animation"}, status=400)
    return web.json_response({"ok": done}, status=200 if done else 404)


async def api_petlibro_migration(request: web.Request) -> web.Response:
    """`POST /api/petlibro/migration`: a Petlibro Local data file (`/data/petlibro_local.json`) as the body, or
    `{"file": <that object>, "apply": ["<serial>", ...], "overwrite_plans": false, "link_pets": false}`. Without `apply` it only reports what
    importing would do; with it, the named devices' plans and upkeep are written to LocalPaw's own stores, and with `link_pets` each pet of the
    same name gets its collar tag as a `petlibro` link (a pet is never created). Nothing is sent
    to a device, and the file's login and notification settings are never read into the answer."""
    runtime = request.app.get("petlibro")
    if runtime is None or not runtime.enabled:
        return web.json_response({"error": "Petlibro is not turned on: set petlibro_enabled in the add-on's options, "
                                           "map its port, and restart"}, status=409)
    body = await _body(request)
    if body is None:
        return web.json_response({"error": "expected the data file or an object holding it as `file`"}, status=400)
    wrapped = isinstance(body.get("file"), dict)
    apply_to = body.get("apply") if wrapped else None
    if apply_to is not None and (not isinstance(apply_to, list) or not all(isinstance(s, str) for s in apply_to)):
        return web.json_response({"error": "`apply` is a list of serial numbers"}, status=400)
    try:
        return web.json_response(await runtime.migration(
            body["file"] if wrapped else body, apply_to, overwrite_plans=bool(body.get("overwrite_plans")) if wrapped else False,
            link_pets=bool(body.get("link_pets")) if wrapped else False))
    except migration.MigrationError as exc:
        return web.json_response({"error": str(exc)}, status=400)


async def api_petlibro_entity(request: web.Request) -> web.Response:
    """`POST /api/petlibro/entity {serial, key, value}`: change one of a device's entities as Home Assistant would.

    `key` is the entity's key (`volume`, `flow_mode`, `mark_cleaned`, ...) and `value` what its component takes: a
    boolean for a switch, a number or a text for the others, anything for a button. It runs through the same parsers
    and the same command path as a Home Assistant command, so a value the device would be refused is refused here
    too; the answer is the receipt, 200 whatever it says, 400 only for a malformed request.
    """
    runtime = request.app.get("petlibro")
    if runtime is None or not runtime.enabled:
        return web.json_response({"error": "Petlibro is not turned on"}, status=409)
    body = await _body(request)
    serial = str((body or {}).get("serial") or "").strip()
    key = str((body or {}).get("key") or "")
    dev = next((d for d in runtime.devices() if d["serial"] == serial), None)
    if body is None or dev is None or "value" not in body:
        return web.json_response({"error": "expected {serial, key, value} for an enrolled device"}, status=400)
    model = dev.get("model") or ""
    entity = ha.entities_for(model).get(key)
    control = ha.control_for(key)
    if entity is None or not control:
        return web.json_response({"error": f"{key!r} is not a setting of this device"}, status=400)
    value = body["value"]
    if entity[0] == "switch":
        word = "ON" if value is True else "OFF" if value is False else ""
    elif entity[0] == "button":
        word = "PRESS"
    else:
        word = "" if isinstance(value, (bool, dict, list)) or value is None else str(value).strip()
    parsed = ha.parse_control(control, word) if word else None
    if parsed is None:
        return web.json_response({"error": f"that is not a value {entity[1]!r} accepts"}, status=400)
    try:
        return web.json_response(await runtime.command(serial, control, parsed))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)


async def api_petlibro_timeline(request: web.Request) -> web.Response:
    """`GET /api/petlibro/timeline?serial=&date=YYYY-MM-DD`: one local day of a device's drinks and the dispenses a feeder
    reported, newest first (today when no date). As the device reported it; never a count."""
    runtime = request.app.get("petlibro")
    if runtime is None or not runtime.enabled:
        return web.json_response({"error": "Petlibro is not turned on"}, status=409)
    try:
        return web.json_response(runtime.timeline(request.query.get("serial", "").strip(),
                                                  request.query.get("date", "").strip() or None))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
