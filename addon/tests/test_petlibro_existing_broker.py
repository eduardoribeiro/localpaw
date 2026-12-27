"""Existing-broker mode (LPW-15, ADR-0013 decision 4): LocalPaw joins a broker the devices already use."""
import json
from types import SimpleNamespace


from localpaw.main.wiring import _petlibro_external_broker
from localpaw.manufacturers.petlibro import service as plservice
from localpaw.manufacturers.petlibro.policy import Policy
from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime

FOUNTAIN = "WF02ABC1234BD0003"
OTHER = "WF02ABC1234BD0009"


def config(**kw):
    base = dict(petlibro_broker_host="", petlibro_broker_port=1883, petlibro_broker_username="",
                petlibro_broker_password="", petlibro_broker_tls=False, petlibro_use_ha_broker=False,
                ha_mqtt_host="core-mosquitto", ha_mqtt_port=1883, ha_mqtt_user="ha", ha_mqtt_pass="pw")
    return SimpleNamespace(**{**base, **kw})


def test_by_default_localpaw_runs_its_own_broker():
    assert _petlibro_external_broker(config()) is None


def test_a_named_host_wins_over_home_assistants_broker():
    got = _petlibro_external_broker(config(petlibro_broker_host="10.0.0.5", petlibro_broker_port=8883,
                                           petlibro_broker_username="u", petlibro_broker_password="p",
                                           petlibro_broker_tls=True, petlibro_use_ha_broker=True))
    assert got == {"host": "10.0.0.5", "port": 8883, "username": "u", "password": "p", "tls": True}


def test_home_assistants_own_broker_can_be_used_with_the_credentials_it_gave_localpaw():
    got = _petlibro_external_broker(config(petlibro_use_ha_broker=True))
    assert got == {"host": "core-mosquitto", "port": 1883, "username": "ha", "password": "pw", "tls": False}


def test_only_the_device_whose_window_is_open_is_enrolled_and_it_keeps_no_credential(tmp_path):
    policy = Policy(tmp_path / "p.json")
    assert policy.enrol_seen(FOUNTAIN) is False, "no window, nobody is listened to"
    policy.open_enrolment(FOUNTAIN, 30)
    assert policy.enrol_seen(OTHER) is False, "a window is for one serial"
    assert policy.enrol_seen("not-a-serial") is False
    assert policy.enrol_seen(FOUNTAIN) is True and policy.is_enrolled(FOUNTAIN)
    assert policy.enrolment()["open"] is False, "the window closes once it is used"
    assert policy.enrol_seen(FOUNTAIN) is True, "and the device stays enrolled"
    assert policy.credentials(FOUNTAIN) is None, "that broker authenticated it, so there is no credential to relay with"
    assert Policy(tmp_path / "p.json").is_enrolled(FOUNTAIN), "it survives a restart"


class Msg:
    def __init__(self, topic, body=b"{}"):
        self.topic, self.payload = topic, body


class Client:
    def __init__(self):
        self.published = []

    async def publish(self, topic, body):
        self.published.append(topic)


class Svc:
    mirror = None

    def __init__(self):
        self.handled = []

    async def handle(self, topic, payload):
        self.handled.append(topic)
        return [("dl/x/sub", b"{}")]

    def _debug_out(self, *_):
        pass


async def test_a_message_from_a_device_nobody_enrolled_is_ignored_in_existing_mode():
    svc, client = Svc(), Client()
    admit = lambda serial: serial == FOUNTAIN  # noqa: E731
    await plservice._serve_one(svc, client, Msg(f"dl/PLWF305/{OTHER}/device/1/post"), admit)
    assert svc.handled == [] and client.published == [], "not enrolled: no answer, nothing recorded"
    await plservice._serve_one(svc, client, Msg(f"dl/PLWF305/{FOUNTAIN}/device/1/post"), admit)
    assert len(svc.handled) == 1 and client.published == ["dl/x/sub"]
    await plservice._serve_one(svc, client, Msg("dl/short"), admit)
    assert len(svc.handled) == 1, "a topic with no serial is dropped"


async def test_with_no_gate_every_message_is_served_as_before():
    svc, client = Svc(), Client()
    await plservice._serve_one(svc, client, Msg(f"dl/PLWF305/{OTHER}/device/1/post"))
    assert len(svc.handled) == 1


def test_the_view_says_which_mode_and_where_without_the_password(tmp_path):
    rt = PetlibroRuntime(str(tmp_path), 18830, True, "UTC")
    assert rt.view()["mode"] == "dedicated" and rt.view()["broker"] is None
    rt.external = {"host": "10.0.0.5", "port": 1883, "username": "u", "password": "secret", "tls": False}
    view = rt.view()
    assert view["mode"] == "existing" and view["broker"] == {"host": "10.0.0.5", "port": 1883}
    assert view["listening"] is False, "not until the broker link is up"
    assert "secret" not in json.dumps(view)
    rt.service.attach_publisher(lambda *_: None)
    assert rt.view()["listening"] is True


async def test_existing_mode_starts_no_broker_and_claims_no_port(tmp_path, monkeypatch):
    rt = PetlibroRuntime(str(tmp_path), 80, True, "UTC", reserved_ports={80: "the device API"})
    rt.external = {"host": "10.0.0.5", "port": 1883, "username": "", "password": "", "tls": False}
    seen = {}

    async def fake_run(service, host, port, policy, **kw):
        seen.update(host=host, port=port, **kw)

    async def idle():
        return None
    monkeypatch.setattr("localpaw.manufacturers.petlibro.runtime.run_service", fake_run)
    monkeypatch.setattr(rt, "_ha_loop", idle)
    monkeypatch.setattr(rt.upstream, "supervise", idle)
    await rt.run()
    assert rt._broker is None and rt._door is None and rt.error == "", "the port clash that stops the dedicated broker does not apply"
    assert (seen["host"], seen["port"], seen["tls"]) == ("10.0.0.5", 1883, False)
    assert seen["admit"] == rt.policy.enrol_seen
