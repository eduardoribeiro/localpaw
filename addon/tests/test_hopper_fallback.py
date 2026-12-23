"""LPW-199: a dual-hopper feeder with one empty hopper is served its meals from the other."""
import json
import time

import pytest

from localpaw.devices.base import Device
from localpaw.http.handlers.feed import hopper_redirect, redirect_meal, wire_feed
from localpaw.http.handlers.state_report import _refetch_if_hopper_redirect_changed


def _dev(dtype="d4s", food1=0, food2=2, on=True):
    d = Device(device_type=dtype, petkit_id=1)
    d.state.update(food1=food1, food2=food2)
    if on is not None:
        d.config["local"] = {"hopperFallback": 1 if on else 0}
    d.config["feed_schedule"] = {"v": 2, "schedule": []}
    return d


@pytest.mark.parametrize("dtype", ["d4s", "d4sh"])
def test_one_empty_hopper_redirects_to_the_other(dtype):
    assert hopper_redirect(_dev(dtype, 0, 2)) == "1>2"
    assert hopper_redirect(_dev(dtype, 2, 0)) == "2>1"


@pytest.mark.parametrize("kw", [
    dict(on=False), dict(on=None),             # off, and never set
    dict(food1=0, food2=0),                    # both empty: nothing to redirect to
    dict(food1=2, food2=2),
    dict(food1=None, food2=2),                 # unknown never redirects
    dict(dtype="d4h"), dict(dtype="d4"),       # not dual-hopper
])
def test_no_redirect(kw):
    assert hopper_redirect(_dev(**kw)) == ""


def test_meal_portions_move_and_add():
    assert redirect_meal({"id": "x", "t": 1, "a1": 2, "a2": 1}, "1>2") == {"id": "x", "t": 1, "a1": 0, "a2": 3}
    assert redirect_meal({"id": "x", "t": 1, "a1": 1, "a2": 4}, "2>1") == {"id": "x", "t": 1, "a1": 5, "a2": 0}
    meal = {"id": "x", "t": 1, "a1": 0, "a2": 3}
    assert redirect_meal(meal, "1>2") is meal, "nothing to move"
    assert redirect_meal(meal, "") is meal


def test_the_wire_changes_but_the_stored_schedule_does_not():
    items = [{"id": "n_1", "t": 100, "a1": 2, "a2": 1}]
    groups = [{"re": "1,2,3,4,5,6,7", "it": items, "itemJsonString": "[]"}]
    latest = [{"id": "s_1", "t": 50, "a1": 2, "a2": 0}]
    g, lt = wire_feed(groups, latest, "d4s", item_json=True, redirect="1>2")
    assert (g[0]["it"][0]["a1"], g[0]["it"][0]["a2"]) == (0, 3)
    assert (lt[0]["a1"], lt[0]["a2"]) == (0, 2)
    assert json.loads(g[0]["itemJsonString"])[0]["a2"] == 3
    assert items[0]["a1"] == 2 and latest[0]["a1"] == 2, "the stored ones are untouched"
    g2, _ = wire_feed(groups, latest, "d4s", item_json=True)
    assert g2[0]["it"][0]["a1"] == 2, "no redirect, no change"


def test_it_asks_the_device_to_fetch_again_only_when_the_redirect_changes():
    d = _dev(food1=0, food2=2)
    _refetch_if_hopper_redirect_changed(d)
    assert len(d.command_queue) == 1 and d.config["hopper_redirect"] == "1>2"
    _refetch_if_hopper_redirect_changed(d)
    assert len(d.command_queue) == 1, "unchanged: no second ask"
    d.state["food1"] = 2
    _refetch_if_hopper_redirect_changed(d)
    assert len(d.command_queue) == 2 and d.config["hopper_redirect"] == "", "refilled: back to the plan"


def test_the_switch_is_a_local_entity_that_refetches():
    from localpaw.ha.categories import get_entities_for_device
    from localpaw.ha.commands import handle_ha_command
    d = _dev(on=None)
    ent = next(e for e in get_entities_for_device(d) if e.unique_id_suffix == "hopper_fallback")
    assert handle_ha_command(d, ent, "ON") is None
    assert d.config["local"]["hopperFallback"] == 1
    assert any(c["payload"] == {"feed_get": "1"} for c in d.command_queue)
    assert hopper_redirect(d) == "1>2"
    assert time.time()


def test_a_single_hopper_feeder_does_not_get_the_switch():
    from localpaw.ha.categories import get_entities_for_device
    for dtype in ("d4", "d4h"):
        d = Device(device_type=dtype, petkit_id=2)
        assert all(e.unique_id_suffix != "hopper_fallback" for e in get_entities_for_device(d))
