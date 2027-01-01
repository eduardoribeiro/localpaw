"""LPW-250: a D4's `real_amount` is tenths of a portion; grams are the owner's figure."""
import pytest

from localpaw.devices.base import Device, Refused
from localpaw.devices.dispensed import DEFAULT_GRAMS_PER_PORTION, apply_dispensed, grams_per_portion
from localpaw.events.normalize import _accumulate_feed_totals
from localpaw.ha.categories import get_entities_for_device
from localpaw.ha.commands import handle_ha_command


def _d4(model="d4"):
    return Device(petkit_id=471029368, device_type=model, serial_number="SN")


def _entity(dev, key):
    return next(e for e in get_entities_for_device(dev) if e.key == key)


def _feed(dev, amount, event_id, day="20261231"):
    _accumulate_feed_totals(dev, {"real_amount": amount, "day": day}, event_id=event_id)


def test_the_feeds_a_d4_reports_become_portions_and_grams():
    dev = _d4()
    for n in range(6):  # the owner's day: six one-portion feeds, each real_amount 10
        _feed(dev, 10, f"e{n}")
    assert dev.state["feedState"]["realAmountTotal"] == 60
    assert dev.state["dispensedPortions"] == 6.0
    assert dev.state["dispensedGrams"] == 60.0  # default 10 g a portion


def test_the_owners_grams_per_portion_rescales_the_grams_straight_away():
    dev = _d4()
    for n in range(4):
        _feed(dev, 10, f"e{n}")
    handle_ha_command(dev, _entity(dev, "grams_per_portion"), "7.5")
    assert grams_per_portion(dev) == 7.5
    assert dev.state["dispensedGrams"] == 30.0
    assert dev.state["dispensedPortions"] == 4.0  # a portion count does not depend on the kibble


@pytest.mark.parametrize("payload", ["0", "-3", "31", "abc"])
def test_a_grams_per_portion_out_of_bounds_is_refused_or_dropped(payload):
    dev = _d4()
    try:
        handle_ha_command(dev, _entity(dev, "grams_per_portion"), payload)
    except Refused:
        pass
    assert grams_per_portion(dev) == DEFAULT_GRAMS_PER_PORTION


def test_nothing_is_published_before_a_feed_has_been_seen():
    dev = _d4()
    apply_dispensed(dev)
    assert "dispensedPortions" not in dev.state and "dispensedGrams" not in dev.state


@pytest.mark.parametrize("model", ["d4h", "d4s", "d4sh", "feeder"])
def test_only_a_d4_is_converted_and_only_a_d4_gets_the_new_entities(model):
    dev = _d4(model)
    _feed(dev, 10, "e1")
    assert "dispensedGrams" not in dev.state
    keys = {e.key for e in get_entities_for_device(dev)}
    assert not keys & {"grams_per_portion", "portions_today"}


def test_a_d4_total_dispensed_reads_grams_and_a_d4s_keeps_its_own_path():
    d4 = _d4()
    assert _entity(d4, "total_dispensed").value_path == "state.dispensedGrams"
    assert _entity(_d4("d4s"), "total_dispensed").value_path == "state.feedState.realAmountTotal"
    assert {"portions_today", "grams_per_portion"} <= {e.key for e in get_entities_for_device(d4)}
