"""Drinks from a fountain's water reports (LPW-194): the adapted tracker, the log and the wiring.

The tracker's constants come from Petlibro Local (MIT) and were tuned on real captures; these tests pin the behaviour
its documentation describes, on synthetic bursts, so a change to either shows up here.
"""
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from localpaw.manufacturers.petlibro import drinks, protocol, water_cap
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.service import Service

T0 = 1_800_000_000_000  # ms


def burst(start_s, weights, **extra):
    """One sample per second from `start_s`; `extra` may be a list per sample (rfid / radarDetected)."""
    out = []
    for i, w in enumerate(weights):
        s = {"ts": T0 + (start_s + i) * 1000, "weight": w, "weightPercent": 70}
        for k, v in extra.items():
            s[k] = v[i] if isinstance(v, list) else v
        out.append(s)
    return out


def test_plain_drink_amount_and_a_paw_that_returns_to_the_old_weight():
    tr = water_cap.Tracker()
    tr.feed(burst(0, [2000] * 40))
    got = tr.feed(burst(40, [1990, 1985, 1982] + [1980] * 40))
    assert [d["fluctuatingWeight"] for d in got] == [20] and got[0]["rfids"] == []
    tr2 = water_cap.Tracker()
    tr2.feed(burst(0, [2000] * 40))
    assert tr2.feed(burst(40, [2004, 2006] + [2000] * 40)) == [], "a paw leaves no drop"


def test_a_radar_fountain_joins_flickers_into_one_drink_and_ignores_a_blip():
    tr = water_cap.Tracker()
    tr.feed(burst(0, [2000] * 15, radarDetected=False))
    seen = [True, False, True, True] + [False] * 3
    drinks_ = tr.feed(burst(15, [1996, 1994, 1992, 1990, 1988, 1986, 1985], radarDetected=seen))
    assert drinks_ == []                                              # still draining
    drinks_ = tr.feed(burst(22, [1985] * 70, radarDetected=False))     # quiet 45 s and still 10 s
    assert [d["fluctuatingWeight"] for d in drinks_] == [15]
    assert drinks_[0]["fluctuatingSeconds"] == 3                       # radar samples that saw something
    blip = water_cap.Tracker()
    blip.feed(burst(0, [2000] * 15, radarDetected=False))
    blip.feed(burst(15, [2000, 2000], radarDetected=[True, False]))
    assert blip.feed(burst(17, [2000] * 70, radarDetected=False)) == []


def test_an_rfid_fountain_names_the_tag_and_a_lifted_reservoir_is_no_drink():
    tr = water_cap.Tracker()
    tr.feed(burst(0, [2400] * 6, rfid=""))
    got = tr.feed(burst(6, [2398, 2392, 2388, 2386, 2386, 2386, 2386], rfid=["T1", "T1", "T1", "", "", "", ""]))
    assert got and got[0]["fluctuatingWeight"] == 14 and got[0]["rfids"] == [{"rfid": "T1", "count": 3}]
    lifted = water_cap.Tracker()
    lifted.feed(burst(0, [2400] * 6, rfid=""))
    assert lifted.feed(burst(6, [0, 0, 0, 3500, 3500, 3500, 3500], rfid="")) == []
    assert lifted.stable is None or lifted.stable == 3500


def test_a_repeated_burst_and_garbage_are_ignored():
    tr = water_cap.Tracker()
    b = burst(0, [2000] * 40)
    tr.feed(b)
    assert tr.feed(b) == [] and tr.feed(None) == [] and tr.feed([5, "x", {"weight": "a"}]) == []


def test_the_log_sums_local_days_dedups_and_drops_noise(tmp_path):
    tz = ZoneInfo("Europe/Lisbon")
    log = drinks.DrinkLog(tmp_path / "d.json")
    now = datetime(2026, 12, 20, 15, 0, tzinfo=tz).timestamp()
    yesterday = datetime(2026, 12, 19, 23, 30, tzinfo=tz).timestamp()
    assert log.record("S", 30, 10, yesterday) and log.record("S", 12, 4, now - 3600)
    assert not log.record("S", 12, 4, now - 3600 + 5), "the same event, seconds later"
    assert not log.record("S", 2, 1, now - 100), "under the noise floor"
    assert not log.record("S", 900, 1, now - 100), "a refill, not a drink"
    assert not log.record("S", True, 1, now - 100)
    assert log.record("S", 8, 3, now - 60)
    f = log.figures("S", tz, now)
    assert f["water_today_ml"] == 20 and f["drinks_today"] == 2 and f["water_yesterday_ml"] == 30
    assert f["last_drink_at"] == now - 60 and f["last_drink_ml"] == 8
    assert drinks.DrinkLog(tmp_path / "d.json").figures("S", tz, now) == f, "it survives a restart"


def test_a_day_is_cut_at_local_midnight_even_across_a_dst_change():
    tz = ZoneInfo("Europe/Lisbon")
    start, end = drinks.day_bounds(datetime(2026, 3, 29, 12, 0, tzinfo=tz).timestamp(), tz)  # clocks go forward
    assert end - start == 23 * 3600
    start, end = drinks.day_bounds(datetime(2026, 10, 25, 12, 0, tzinfo=tz).timestamp(), tz)  # and back
    assert end - start == 25 * 3600


def test_the_log_keeps_sixty_days_and_survives_a_damaged_file(tmp_path):
    log = drinks.DrinkLog(tmp_path / "d.json")
    now = 1_800_000_000.0
    log.record("S", 10, 1, now - 70 * 86400)
    log.record("S", 10, 1, now)
    assert log.figures("S", timezone.utc, now)["drinks_today"] == 1 and len(log._drinks["S"]) == 1
    (tmp_path / "bad.json").write_text("{nope")
    assert drinks.DrinkLog(tmp_path / "bad.json").figures("S", timezone.utc, now)["drinks_today"] == 0


async def test_the_service_hands_a_finished_drink_to_its_callback_and_a_failure_stays_inside():
    svc = Service(timezone.utc)
    seen = []
    svc.on_drink = lambda serial, d: seen.append((serial, d["fluctuatingWeight"]))
    topic = protocol.topic("PLWF106", "WF01ABC1234BD0001", "event", "post")
    for content in (burst(0, [2000] * 40), burst(40, [1990, 1985, 1982] + [1980] * 40)):
        await svc.handle(topic, json.dumps({"cmd": "WATER_CAP_EVENT", "msgId": "m", "content": content}).encode())
    assert seen == [("WF01ABC1234BD0001", 20)]
    svc.on_drink = lambda *a: 1 / 0
    svc.trackers["WF01ABC1234BD0001"] = water_cap.Tracker()
    for content in (burst(100, [2000] * 40), burst(140, [1990, 1985, 1982] + [1980] * 40)):
        await svc.handle(topic, json.dumps({"cmd": "WATER_CAP_EVENT", "msgId": "m", "content": content}).encode())


def test_the_ha_entities_appear_only_for_a_device_that_has_drink_figures():
    dev = {"serial": "S1", "model": "PLWF116", "enrolled": True, "online": True, "rssi": None,
           "readings": {"water_grams": 1, "water_today_ml": 42.5, "water_yesterday_ml": 60.0, "drinks_today": 3,
                        "last_drink_at": 1_800_000_000.0, "last_drink_ml": 9.0}}
    doc = plha.state_document(dev)
    assert doc["water_today_ml"] == 42.5 and doc["drinks_today"] == 3 and doc["last_drink_ml"] == 9.0
    assert doc["last_drink"].endswith("+00:00")
    assert "water_today_ml" not in plha.state_document({**dev, "readings": {"water_grams": 1}})
    assert {"water_today_ml", "water_yesterday_ml", "drinks_today", "last_drink", "last_drink_ml"} <= set(
        plha.entities_for("PLWF116"))
