"""LPW-250: an opt-in, clearly assumed estimate of what a D4 ate; it measures nothing."""
import pytest

from localpaw.devices.base import Device, Refused
from localpaw.devices.bowl_estimate import (FEED_LOG_KEY, FEED_LOG_MAX, apply_bowl_estimate,
                                            clean_bowl, delay_minutes, estimate, record_feed)
from localpaw.events.normalize import _accumulate_feed_totals
from localpaw.ha.categories import get_entities_for_device
from localpaw.ha.commands import handle_ha_command
from localpaw.manufacturers.petkit.commands import ALL_ACTIONS, LOCAL_ONLY_ACTIONS

HOUR = 3600.0


def _d4(model="d4"):
    return Device(petkit_id=471029368, device_type=model, serial_number="SN")


def _entity(dev, key):
    return next(e for e in get_entities_for_device(dev) if e.key == key)


def _on(dev, delay=None):
    handle_ha_command(dev, _entity(dev, "eat_estimate"), "ON")
    if delay is not None:
        handle_ha_command(dev, _entity(dev, "eat_delay"), str(delay))


def test_the_model_is_eaten_after_the_delay_and_in_the_bowl_until_then():
    feeds = [{"ts": 100.0, "p": 1.0}, {"ts": 100.0 + 2 * HOUR, "p": 1.0}]
    kw = dict(day_start=0.0, delay_seconds=HOUR, grams_per_portion=10.0, cleaned_at=None)
    assert estimate(feeds, now=100.0 + 0.5 * HOUR, **kw) == (0.0, 10.0)   # first still in the bowl
    assert estimate(feeds, now=100.0 + 1.5 * HOUR, **kw) == (10.0, 0.0)   # first eaten, bowl empty
    assert estimate(feeds, now=100.0 + 2.5 * HOUR, **kw) == (10.0, 10.0)  # second is in the bowl


def test_only_todays_eaten_counts_but_the_bowl_is_whatever_is_pending():
    feeds = [{"ts": 10.0, "p": 1.0}, {"ts": 1000.0, "p": 2.0}]
    eaten, bowl = estimate(feeds, now=1000.0 + 2 * HOUR, day_start=500.0, delay_seconds=HOUR,
                           grams_per_portion=10.0, cleaned_at=None)
    assert (eaten, bowl) == (20.0, 0.0)  # the 10.0 feed is yesterday's


def test_cleaning_the_bowl_discards_what_was_in_it_rather_than_counting_it_eaten():
    feeds = [{"ts": 0.0, "p": 1.0}, {"ts": 0.0, "p": 1.0}]
    kw = dict(day_start=0.0, delay_seconds=HOUR, grams_per_portion=10.0)
    assert estimate(feeds, now=2 * HOUR, cleaned_at=0.5 * HOUR, **kw) == (0.0, 0.0)
    # a feed after the clean counts again, and one long finished before it was eaten
    later = feeds + [{"ts": 0.6 * HOUR, "p": 1.0}]
    assert estimate(later, now=3 * HOUR, cleaned_at=0.5 * HOUR, **kw) == (10.0, 0.0)


def test_it_is_off_by_default_and_publishes_nothing_until_switched_on():
    dev = _d4()
    record_feed(dev, "e1", 100.0, 10)
    apply_bowl_estimate(dev, 100.0 + 2 * HOUR)
    assert "estimatedEatenGrams" not in dev.state and "estimatedBowlGrams" not in dev.state
    _on(dev, 60)
    apply_bowl_estimate(dev, 100.0 + 2 * HOUR)
    assert dev.state["estimatedEatenGrams"] == 10.0 and dev.state["estimatedBowlGrams"] == 0.0
    handle_ha_command(dev, _entity(dev, "eat_estimate"), "OFF")
    assert "estimatedEatenGrams" not in dev.state  # switching off clears them again


def test_a_real_feed_event_feeds_the_estimate_once_even_when_the_report_is_retried():
    dev = _d4()
    _on(dev, 60)
    content = {"real_amount": 10, "day": "20261231", "completed_at": 1000.0}
    for _ in range(3):  # the same report, retried
        _accumulate_feed_totals(dev, content, event_id="e1")
    assert len(dev.config[FEED_LOG_KEY]) == 1 and dev.config[FEED_LOG_KEY][0]["p"] == 1.0


def test_grams_follow_grams_per_portion_and_the_delay_is_bounded():
    dev = _d4()
    record_feed(dev, "e1", 100.0, 20)  # two portions
    _on(dev, 60)
    handle_ha_command(dev, _entity(dev, "grams_per_portion"), "7.5")
    apply_bowl_estimate(dev, 100.0 + 2 * HOUR)
    assert dev.state["estimatedEatenGrams"] == 15.0
    dev.config.setdefault("local", {})["eatDelayMinutes"] = 99999
    assert delay_minutes(dev) == 480
    with pytest.raises(Refused):
        handle_ha_command(dev, _entity(dev, "eat_delay"), "2")


def test_bowl_cleaned_stamps_locally_sends_nothing_and_is_a_d4_only_button():
    dev = _d4()
    record_feed(dev, "e1", 1000.0, 10)
    _on(dev, 60)
    assert handle_ha_command(dev, _entity(dev, "clean_bowl"), "PRESS") is None
    assert dev.config["local"]["bowlCleanedAt"] > 0
    assert dev.state["estimatedBowlGrams"] == 0.0
    assert "clean_bowl" not in ALL_ACTIONS and "clean_bowl" in LOCAL_ONLY_ACTIONS  # never a device command
    for model in ("d4h", "d4s", "d4sh", "feeder"):
        keys = {e.key for e in get_entities_for_device(_d4(model))}
        assert not keys & {"clean_bowl", "eat_estimate", "eat_delay", "estimated_eaten", "estimated_bowl"}


def test_the_feed_log_stays_bounded_and_a_non_d4_keeps_none():
    dev = _d4()
    for n in range(FEED_LOG_MAX + 25):
        record_feed(dev, f"e{n}", float(n), 10)
    assert len(dev.config[FEED_LOG_KEY]) == FEED_LOG_MAX
    other = _d4("d4s")
    record_feed(other, "e1", 1.0, 10)
    assert FEED_LOG_KEY not in other.config
    assert clean_bowl(other) > 0 and "estimatedBowlGrams" not in other.state
