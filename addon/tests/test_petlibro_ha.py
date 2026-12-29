"""Petlibro devices as Home Assistant entities: read-only, only for readings the device sent."""
import json

from localpaw.manufacturers.petlibro import ha as plha

SERIAL = "WF04010302AB61323F2F"


def dev(**kw):
    base = {"serial": SERIAL, "model": "PLWF116", "enrolled": True, "online": True, "rssi": -60,
            "software": "0.3.61", "hardware": "1.0.0",
            "readings": {"water_grams": 2746, "water_percent": 80, "battery_percent": 100, "pump_on": True,
                         "light_on": True, "low_water": False, "low_water_below_g": 750,
                         "filter_due_ms": 1798664225717}}
    base.update(kw)
    return base


class FakePublisher:
    def __init__(self, connected=True):
        self.connected = connected
        self.sent: list[tuple[str, str]] = []

    async def publish_raw(self, topic, payload, *, retain=True):
        if not self.connected:
            return False
        self.sent.append((topic, payload))
        return True

    def topics(self):
        return [t for t, _ in self.sent]


def test_state_document_has_only_what_the_device_sent_and_a_utc_filter_date():
    doc = plha.state_document(dev())
    assert doc["water_grams"] == 2746 and doc["pump_on"] is True and doc["rssi"] == -60
    assert doc["filter_due"].endswith("+00:00") and "low_water_below_g" not in doc
    assert plha.state_document(dev(readings={}, rssi=None)) == {}
    assert "battery_percent" not in plha.state_document(dev(readings={"water_grams": 1}))


async def test_each_entity_is_announced_once_with_stable_ids_and_state_follows():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    await ha.sync([dev()])
    configs = {t: json.loads(p) for t, p in pub.sent if t.endswith("/config") and p}
    assert f"homeassistant/sensor/petlibro_{SERIAL}_water_grams/config" in configs
    assert f"homeassistant/switch/petlibro_{SERIAL}_pump/config" in configs
    pump = configs[f"homeassistant/switch/petlibro_{SERIAL}_pump/config"]
    assert pump["unique_id"] == f"petlibro_{SERIAL}_pump" and pump["device"]["identifiers"] == [f"petlibro_{SERIAL}"]
    assert pump["state_topic"] == f"localpaw/petlibro/{SERIAL}/state"
    assert pump["command_topic"] == f"localpaw/petlibro/{SERIAL}/cmd/pump", "never under localpaw/+/cmd/+"
    assert configs[f"homeassistant/switch/petlibro_{SERIAL}_light/config"]["command_topic"].endswith("/cmd/light")
    n = len(pub.sent)
    await ha.sync([dev()])
    assert len(pub.sent) == n, "nothing changed, nothing published"
    assert json.loads(dict(pub.sent)[f"localpaw/petlibro/{SERIAL}/state"])["water_grams"] == 2746
    assert dict(pub.sent)[f"localpaw/petlibro/{SERIAL}/availability"] == "online"


async def test_no_entity_for_a_reading_that_was_never_sent_and_none_for_an_unseen_device():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    await ha.sync([dev(readings={"water_grams": 10}, rssi=None)])
    configs = [t for t, p in pub.sent if t.endswith("/config") and p]
    # The scale is the only READING announced; the upkeep controls (LPW-102) are LocalPaw's own and come with any report.
    assert [t for t in configs if "/sensor/" in t] == [f"homeassistant/sensor/petlibro_{SERIAL}_water_grams/config"]
    assert {t.split("/")[1] for t in configs} <= {"sensor", "button", "number"}
    pub2 = FakePublisher()
    await plha.PetlibroHA(pub2).sync([dev(readings={}, rssi=None)])
    assert pub2.sent == []


async def test_a_device_that_goes_quiet_is_announced_offline_and_a_new_reading_adds_its_entity():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    await ha.sync([dev(readings={"water_grams": 10})])
    await ha.sync([dev(readings={"water_grams": 10}, online=False)])
    assert dict(pub.sent)[f"localpaw/petlibro/{SERIAL}/availability"] == "offline"
    await ha.sync([dev(readings={"water_grams": 10, "battery_percent": 90})])
    assert f"homeassistant/sensor/petlibro_{SERIAL}_battery_percent/config" in pub.topics()


async def test_reset_replays_everything_and_a_down_broker_publishes_nothing_and_never_raises():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    await ha.sync([dev()])
    first = len(pub.sent)
    ha.reset()
    await ha.sync([dev()])
    assert len(pub.sent) == 2 * first - len(plha.OLD_BINARY_SENSORS), "the 3.10.0 clean-up is not repeated"
    down = FakePublisher(connected=False)
    await plha.PetlibroHA(down).sync([dev()])
    assert down.sent == []

    class Boom(FakePublisher):
        async def publish_raw(self, *a, **k):
            raise RuntimeError("broker gone")
    await plha.PetlibroHA(Boom()).sync([dev()])


async def test_a_device_that_is_not_enrolled_is_not_published():
    pub = FakePublisher()
    await plha.PetlibroHA(pub).sync([dev(enrolled=False)])
    assert pub.sent == []


async def test_the_read_only_binary_sensors_of_3_10_0_are_cleared_once():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    await ha.sync([dev()])
    cleared = [t for t, p in pub.sent if p == "" and "/binary_sensor/" in t]
    # The pump and light switches replaced read-only binary sensors in 3.11.0, the light schedule's in LPW-116.
    assert sorted(cleared) == [f"homeassistant/binary_sensor/petlibro_{SERIAL}_light_on/config",
                               f"homeassistant/binary_sensor/petlibro_{SERIAL}_light_scheduled/config",
                               f"homeassistant/binary_sensor/petlibro_{SERIAL}_pump_on/config"]
    await ha.sync([dev(readings={**dev()["readings"], "battery_percent": 50})])
    assert len([t for t, p in pub.sent if p == "" and "/binary_sensor/" in t]) == 3


async def test_only_on_and_off_are_obeyed_and_a_refusal_never_raises():
    ha = plha.PetlibroHA(FakePublisher())
    calls = []

    async def command(serial, control, on):
        calls.append((serial, control, on))
        return {"state": "sent", "detail": ""}
    base = f"localpaw/petlibro/{SERIAL}/cmd"
    await ha.handle_command(f"{base}/pump", b"ON", command)
    await ha.handle_command(f"{base}/light", b" off ", command)
    for topic, payload in ((f"{base}/pump", b"TOGGLE"), (f"{base}/feed", b"ON"), (f"{base}/pump", b""),
                           ("localpaw/petlibro/x/cmd", b"ON"), ("localpaw/1234/cmd/pump", b"ON")):
        await ha.handle_command(topic, payload, command)
    assert calls == [(SERIAL, "pump", True), (SERIAL, "light", False)]

    async def refuses(*a):
        raise ValueError("that device is not enrolled")
    await ha.handle_command(f"{base}/pump", b"ON", refuses)


async def test_the_clock_offset_is_a_diagnostic_sensor_only_once_the_device_has_one():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    await ha.sync([dev()])
    assert not any("clock_offset_s" in t for t in pub.topics())
    await ha.sync([dev(readings={"water_grams": 2746, "clock_offset_s": -4})])
    configs = {t: json.loads(p) for t, p in pub.sent if t.endswith("/config") and p}
    clock = configs[f"homeassistant/sensor/petlibro_{SERIAL}_clock_offset_s/config"]
    assert clock["entity_category"] == "diagnostic" and clock["unit_of_measurement"] == "s"
    assert json.loads(dict(pub.sent)[f"localpaw/petlibro/{SERIAL}/state"])["clock_offset_s"] == -4


async def test_flow_entities_appear_once_the_mode_is_reported_and_write_back_to_their_own_topics():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    await ha.sync([dev()])
    assert not any("flow" in t for t in pub.topics())
    await ha.sync([dev(readings={"water_grams": 1, "flow_mode": "continuous"})])
    configs = {t: json.loads(p) for t, p in pub.sent if t.endswith("/config") and p}
    mode = configs[f"homeassistant/select/petlibro_{SERIAL}_flow_mode/config"]
    assert mode["options"] == ["continuous", "intermittent", "smart"], "the cordless model has the sensor mode"
    assert mode["command_topic"].endswith("/cmd/flow_mode")
    on = configs[f"homeassistant/number/petlibro_{SERIAL}_flow_on_min/config"]
    assert on["command_topic"].endswith("/cmd/flow_on_min") and on["min"] == 1 and on["max"] == 1440
    state = json.loads(dict(pub.sent)[f"localpaw/petlibro/{SERIAL}/state"])
    assert state["flow_mode"] == "continuous" and state["flow_on_min"] is None, "unknown until the device reports it"


async def test_flow_commands_are_parsed_and_junk_is_dropped():
    ha = plha.PetlibroHA(FakePublisher())
    calls = []

    async def command(serial, control, value):
        calls.append((control, value))
        return {"state": "sent", "detail": ""}
    base = f"localpaw/petlibro/{SERIAL}/cmd"
    await ha.handle_command(f"{base}/flow_mode", b"Intermittent", command)
    await ha.handle_command(f"{base}/flow_on_min", b"15.0", command)
    await ha.handle_command(f"{base}/flow_off_min", b"20", command)
    for topic, payload in ((f"{base}/flow_mode", b"pulse"), (f"{base}/flow_on_min", b"2.5"),
                           (f"{base}/flow_on_min", b"nan"), (f"{base}/flow_on_min", b"inf"), (f"{base}/flow_off_min", b"x"),
                           (f"{base}/flow_mode", b"ON")):
        await ha.handle_command(topic, payload, command)
    assert calls == [("flow_mode", "intermittent"), ("flow_on_min", 15), ("flow_off_min", 20)]


async def test_a_feeder_gets_its_own_entities_and_a_last_fed_timestamp_and_no_fountain_ones():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    feeder = dev(serial="AF06ABC1234BD0001", model="PLAF301", readings={
        "last_feed_result": "OK", "last_feed_portions": 4, "last_feed_source": "scheduled",
        "last_fed_at": 1_800_000_000.0, "clock_offset_s": 2})
    await ha.sync([feeder])
    configs = {t: json.loads(p) for t, p in pub.sent if t.endswith("/config") and p}
    names = {t.split("/")[-2] for t in configs}
    assert {"petlibro_AF06ABC1234BD0001_last_fed", "petlibro_AF06ABC1234BD0001_last_feed_result",
            "petlibro_AF06ABC1234BD0001_clock_offset_s"} <= names
    assert not any("water" in n or "pump" in n or "flow" in n for n in names)
    state = json.loads(dict(pub.sent)["localpaw/petlibro/AF06ABC1234BD0001/state"])
    assert state["last_fed"].startswith("2027-01-15") and state["last_feed_portions"] == 4


async def test_a_feeder_with_a_plan_gets_a_next_meal_timestamp():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    serial = "AF06ABC1234BD0001"
    feeder = dev(serial=serial, model="PLAF301", readings={"next_meal_at": 1_800_000_000.0})
    await ha.sync([feeder])
    configs = {t: json.loads(p) for t, p in pub.sent if t.endswith("/config") and p}
    assert configs[f"homeassistant/sensor/petlibro_{serial}_next_meal/config"]["device_class"] == "timestamp"
    assert json.loads(dict(pub.sent)[f"localpaw/petlibro/{serial}/state"])["next_meal"].startswith("2027-01-15")


async def test_feed_now_cannot_be_started_from_a_home_assistant_topic():
    ha = plha.PetlibroHA(FakePublisher())
    calls = []

    async def command(serial, control, value):
        calls.append((control, value))
        return {"state": "sent", "detail": ""}
    for payload in (b"1", b"2", b"ON", b"feed"):
        await ha.handle_command(f"localpaw/petlibro/{SERIAL}/cmd/feed_now", payload, command)
    assert calls == [], "a retained message there would feed again at every reconnect"


async def test_forgetting_clears_every_retained_topic_of_the_device_even_after_a_restart():
    """LPW-161: the entities stay in Home Assistant unless an empty retained payload goes to each topic. After a
    restart nothing is remembered as announced, so the topics come from the model's whole entity table."""
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    assert await ha.remove(SERIAL, "PLWF116") is True
    sent = dict(pub.sent)
    assert all(payload == "" for payload in sent.values())
    topics = set(sent)
    for key in plha.entities_for("PLWF116"):
        component = plha.entities_for("PLWF116")[key][0]
        name = f"petlibro_{SERIAL}_{plha.CONTROL_OF.get(key, key) if component == 'switch' else key}"
        assert f"homeassistant/{component}/{name}/config" in topics, key
    assert f"homeassistant/binary_sensor/petlibro_{SERIAL}_pump_on/config" in topics  # the retired 3.10.0 sensors
    assert f"localpaw/petlibro/{SERIAL}/state" in topics and f"localpaw/petlibro/{SERIAL}/availability" in topics
    assert not any(SERIAL not in t for t in topics), "nothing of another device"


async def test_removing_while_home_assistant_is_down_removes_nothing_and_says_false():
    pub = FakePublisher(connected=False)
    assert await plha.PetlibroHA(pub).remove(SERIAL, "PLWF116") is False and pub.sent == []


async def test_a_removed_device_is_announced_afresh_if_it_comes_back():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    await ha.sync([dev()])
    first = len(pub.sent)
    await ha.sync([dev()])
    assert len(pub.sent) == first, "unchanged: nothing re-sent"
    await ha.remove(SERIAL, "PLWF116")
    pub.sent.clear()
    await ha.sync([dev()])
    assert any(t.endswith("/config") and p for t, p in pub.sent), "its entities are announced again"


async def test_a_switched_off_install_marks_its_devices_offline_once():
    pub = FakePublisher()
    ha = plha.PetlibroHA(pub)
    await ha.mark_offline([SERIAL])
    await ha.mark_offline([SERIAL])
    assert pub.sent == [(f"localpaw/petlibro/{SERIAL}/availability", "offline")]


def test_cordless_readings_become_binary_sensors_only_when_reported():
    readings = {"water_grams": 1, "charging": True, "on_ac_power": True, "pet_detected": False}
    doc = plha.state_document(dev(readings=readings))
    assert doc["charging"] is True and doc["on_ac_power"] is True and doc["pet_detected"] is False
    keys = ("charging", "on_ac_power", "pet_detected")
    configs = {p["unique_id"]: p for _, p in plha.discovery(dev(), list(keys), "homeassistant")}
    assert configs[f"petlibro_{SERIAL}_charging"]["device_class"] == "battery_charging"
    assert configs[f"petlibro_{SERIAL}_pet_detected"]["value_template"].startswith("{{ 'ON' if value_json.pet_detected")
    # A wired fountain never reports them, so the state document carries none.
    assert not {"charging", "on_ac_power", "pet_detected"} & set(plha.state_document(dev(readings={"water_grams": 1})))


async def test_smart_is_offered_only_to_the_cordless_or_a_fountain_already_in_it():
    for model, readings, want in (("PLWF106", {}, ["continuous", "intermittent"]),
                                  ("PLWF105", {"flow_mode": "continuous"}, ["continuous", "intermittent"]),
                                  ("PLWF106", {"flow_mode": "smart"}, ["continuous", "intermittent", "smart"]),
                                  ("PLWF116", {}, ["continuous", "intermittent", "smart"])):
        assert plha.flow_options({"model": model, "readings": readings}) == want, (model, readings)


def test_a_feeder_has_a_clock_threshold_number_that_shows_zero_for_the_default_and_a_polar_has_none():
    feeder = {"serial": "AF06ABC1234BD0001", "model": "PLAF301", "online": True, "readings": {"clock_offset_s": 2},
              "settings": {"clock_threshold_secs": 12}}
    keys = {e["key"]: e for e in plha.panel_entities(feeder)}
    assert keys["clock_threshold_secs"]["component"] == "number" and keys["clock_threshold_secs"]["value"] == 12
    assert keys["clock_threshold_secs"]["writable"]
    assert plha.state_document({**feeder, "settings": {}})["clock_threshold_secs"] == 0
    polar = {**feeder, "serial": "AF05ABC1234BD0001", "model": "PLAF109"}
    assert "clock_threshold_secs" not in plha.entities_for("PLAF109") and "clock_threshold_secs" not in {
        e["key"] for e in plha.panel_entities(polar)}
    assert plha.parse_control("clock_threshold", "30") == 30 and plha.parse_control("clock_threshold", "0") == 0
    for bad in ("4", "301", "x", "12.5"):
        assert plha.parse_control("clock_threshold", bad) is None


def test_a_fountain_offers_a_calibrate_scale_button_that_presses_and_shows_the_devices_answer():
    d = dev(readings={"water_grams": 100, "scale_calibration": "zeroed"})
    keys = {e["key"]: e for e in plha.panel_entities(d)}
    assert keys["calibrate_scale"]["component"] == "button" and keys["calibrate_scale"]["writable"]
    assert keys["scale_calibration"]["value"] == "zeroed"
    assert plha.parse_control("calibrate_scale", "PRESS") is True
    assert plha.parse_control("calibrate_scale", "junk") is None
    assert plha.control_for("calibrate_scale") == "calibrate_scale"
