"""LPW-237: PetKit's readings as notification conditions (ADR-0019 slice 4)."""
from __future__ import annotations

import time

import pytest

from localpaw.devices.base import Device
from localpaw.main import notify
from localpaw.manufacturers.petkit import cards, conditions
from localpaw.notifications.conditions import Condition, Severity
from localpaw.notifications.engine import Notifier


def ent(key, value):
    return {"key": key, "value": value, "component": "binary_sensor", "name": key}


def by_kind(found):
    return {c.kind: c for c in found}


def test_every_card_rule_has_a_notification_kind_so_the_two_cannot_drift():
    assert {rule[0] for rule in cards.ALERT_RULES} == set(conditions.KINDS)


def test_a_full_waste_bin_is_active_and_a_clear_one_is_reported_cleared():
    full = by_kind(conditions.conditions("10", "T5 0010", [ent("waste_bin", 1)]))["waste_full"]
    assert full.active and full.manufacturer == "petkit" and "waste bin is full" in full.message
    assert not by_kind(conditions.conditions("10", "T5 0010", [ent("waste_bin", 0)]))["waste_full"].active


def test_an_absent_or_unknown_reading_says_nothing():
    assert conditions.conditions("10", "x", [ent("waste_bin", None)]) == []
    assert conditions.conditions("10", "x", []) == []
    assert conditions.conditions("10", "x", [ent("something_else", 1)]) == []


def test_two_hoppers_are_one_low_food_condition_that_names_the_empty_one():
    both = by_kind(conditions.conditions("10", "D4S 0010", [ent("hopper1_level", 0), ent("hopper2_level", 2)]))
    assert len(both) == 1 and both["low_food"].active and "hopper 1 is empty" in both["low_food"].message
    assert "hopper 2" not in both["low_food"].message
    ok = conditions.conditions("10", "D4S 0010", [ent("hopper1_level", 2), ent("hopper2_level", 1)])
    assert [c.active for c in ok] == [False]
    both_empty = conditions.conditions("10", "x", [ent("hopper1_level", 0), ent("hopper2_level", 0)])[0]
    assert "hopper 1 is empty and hopper 2 is empty" in both_empty.message


def test_food_low_is_never_a_condition_because_its_meaning_is_not_established():
    assert conditions.conditions("10", "x", [ent("food_low", 1)]) == []


@pytest.mark.parametrize("key, kind", [("water_lack", "low_water"), ("replace_filter", "filter_due"),
                                       ("low_battery", "battery_low"), ("liquid_lack", "low_liquid")])
def test_each_card_alert_has_its_kind(key, kind):
    assert by_kind(conditions.conditions("10", "x", [ent(key, 1)]))[kind].active


def test_offline_needs_a_device_that_was_heard_once():
    assert conditions.offline("10", "x", seen=False, stale=True) == []
    [c] = conditions.offline("10", "x", seen=True, stale=True)
    assert c.kind == "offline" and c.active and c.manufacturer == "petkit"
    assert not conditions.offline("10", "x", seen=True, stale=False)[0].active


class Registry:
    def __init__(self, *devices):
        self._d = list(devices)

    def all(self):
        return self._d


def _litter(**kw):
    d = Device(petkit_id=100, device_type="t4", **kw)
    d.state = {"boxFull": 1}
    return d


def test_collect_reads_the_device_like_the_card_and_judges_offline_by_the_shared_liveness_rule():
    now = time.time()
    quiet = _litter(last_seen=now - 10_000)
    found = by_kind(notify.collect(Registry(quiet), None, None, offline_timeout=600, now=now))
    assert found["waste_full"].active and found["offline"].active
    # a device that went to MQTT and stopped polling HTTP is not offline: its MQTT contact counts
    mqtt = _litter(last_seen=now - 10_000, last_mqtt=now - 5)
    assert not by_kind(notify.collect(Registry(mqtt), None, None, offline_timeout=600, now=now))["offline"].active
    # never heard from: not "offline", not here yet
    assert "offline" not in by_kind(notify.collect(Registry(_litter()), None, None, offline_timeout=600, now=now))


def test_collect_survives_a_device_that_raises(monkeypatch):
    def boom(_d):
        raise RuntimeError("bad state")
    monkeypatch.setattr(notify, "resolved_entities", boom)
    assert notify.collect(Registry(_litter(last_seen=1.0)), None, None, 600, now=2.0)[0].kind == "offline"


def test_the_layer_says_a_full_bin_once_and_a_restart_does_not_repeat_it(tmp_path):
    path = str(tmp_path / "n.json")
    n = Notifier(path, grace=0)
    found = conditions.conditions("100", "T4 0100", [ent("waste_bin", 1)])
    first = n.observe(found)
    assert [m["kind"] for m in first] == ["waste_full"] and first[0]["device"]["manufacturer"] == "petkit"
    assert n.observe(found) == []
    assert Notifier(path, grace=0).observe(found) == []


def test_waste_full_and_door_jammed_are_on_by_default(tmp_path):
    n = Notifier(str(tmp_path / "n.json"))
    for kind in ("waste_full", "door_jammed"):
        assert n.enabled(Condition("petkit", "1", "x", kind, True, Severity.WARNING, "t", "m"))


# ---- the Bluetooth fountains' own entity keys (LPW-241) -----------------------------------------------------------------
@pytest.mark.parametrize("key, kind", [("ctw3_water_lack", "low_water"), ("w5_water_missing", "low_water"),
                                       ("ctw3_filter_warn", "filter_due"), ("w5_filter_warn", "filter_due"),
                                       ("ctw3_low_battery", "battery_low"), ("ctw3_breakdown", "fault"),
                                       ("w5_breakdown", "fault")])
def test_a_ctw3_or_w5_fountain_now_raises_a_condition_and_a_card_alert(key, kind):
    assert by_kind(conditions.conditions("9", "CTW3 0009", [ent(key, 1)]))[kind].active
    assert not by_kind(conditions.conditions("9", "CTW3 0009", [ent(key, 0)]))[kind].active
    assert [a["key"] for a in cards.alerts_for([ent(key, 1)])] == [key]
    assert cards.alerts_for([ent(key, 0)]) == []


def test_a_cloud_fountain_and_a_ctw3_that_both_need_water_are_one_kind_each_per_device():
    found = conditions.conditions("9", "x", [ent("ctw3_water_lack", 1), ent("ctw3_filter_warn", 0)])
    assert {(c.kind, c.active) for c in found} == {("low_water", True), ("filter_due", False)}


def test_a_breakdown_is_a_problem_and_off_until_chosen(tmp_path):
    fault = by_kind(conditions.conditions("9", "x", [ent("ctw3_breakdown", 1)]))["fault"]
    assert fault.severity.value == "problem"
    assert not Notifier(str(tmp_path / "n.json")).enabled(fault)
