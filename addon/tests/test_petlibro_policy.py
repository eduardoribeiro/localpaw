"""Who may connect to the Petlibro broker and what they may say (no broker needed)."""
import json

import pytest

from localpaw.manufacturers.petlibro.policy import INTERNAL_CLIENT_ID, INTERNAL_USER, Policy

SERIAL = "WF01ABC1234BD0001"
OTHER = "WF03XYZ9999BA0002"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(tmp_path=None, clock=None):
    return Policy(str(tmp_path / "petlibro.json") if tmp_path else None, clock or Clock())


def test_a_device_that_was_never_enrolled_is_refused():
    ok, why = make().authenticate(SERIAL, "u", "p")
    assert not ok and why == "not enrolled"


def test_a_client_id_that_is_not_a_petlibro_serial_is_refused_even_in_a_window():
    p = make()
    ok, why = p.authenticate("localpaw-bridge", "u", "p")
    assert not ok and "serial" in why


def test_enrolment_learns_the_devices_own_credentials_once_and_closes():
    p = make()
    p.open_enrolment(SERIAL)
    assert p.authenticate(SERIAL, "devuser", "devpass") == (True, "")
    assert p.is_enrolled(SERIAL) and not p.enrolment()["open"]
    assert p.authenticate(SERIAL, "devuser", "devpass")[0]
    assert not p.authenticate(SERIAL, "devuser", "other")[0]
    assert not p.authenticate(SERIAL, "other", "devpass")[0]


def test_the_window_admits_only_the_serial_it_was_opened_for():
    p = make()
    p.open_enrolment(SERIAL)
    assert not p.authenticate(OTHER, "u", "p")[0] and not p.is_enrolled(OTHER)
    assert p.enrolment()["open"], "a refused stranger does not close the window"


def test_the_window_expires():
    clock = Clock()
    p = make(clock=clock)
    p.open_enrolment(SERIAL, seconds=30)
    clock.t += 31
    assert not p.authenticate(SERIAL, "u", "p")[0]
    assert p.enrolment() == {"open": False, "serial": "", "seconds_left": 0.0}


def test_a_window_cannot_replace_a_working_devices_credentials():
    p = make()
    p.open_enrolment(SERIAL)
    p.authenticate(SERIAL, "a", "b")
    with pytest.raises(ValueError, match="already enrolled"):
        p.open_enrolment(SERIAL)
    assert not p.authenticate(SERIAL, "new", "creds")[0]


def test_forgetting_is_the_only_way_to_change_credentials():
    p = make()
    p.open_enrolment(SERIAL)
    p.authenticate(SERIAL, "a", "b")
    assert p.forget(SERIAL) and not p.forget(SERIAL)
    p.open_enrolment(SERIAL)
    assert p.authenticate(SERIAL, "c", "d")[0] and not p.authenticate(SERIAL, "a", "b")[0]


def test_an_unknown_model_cannot_be_enrolled():
    with pytest.raises(ValueError, match="known Petlibro model"):
        make().open_enrolment("ZZ99ABC")


def test_the_window_length_is_capped():
    assert make().open_enrolment(SERIAL, seconds=99999) <= 600


def test_credentials_persist_and_the_panel_view_never_contains_them(tmp_path):
    p = make(tmp_path)
    p.open_enrolment(SERIAL)
    p.authenticate(SERIAL, "secretuser", "secretpass")
    again = make(tmp_path)
    assert again.is_enrolled(SERIAL) and again.authenticate(SERIAL, "secretuser", "secretpass")[0]
    assert "secret" not in json.dumps(again.enrolment()) and again.enrolled() == [SERIAL]
    assert oct((tmp_path / "petlibro.json").stat().st_mode & 0o777) in ("0o600", "0o644")


def test_a_damaged_credential_file_loads_as_empty(tmp_path):
    (tmp_path / "petlibro.json").write_text("{not json")
    assert make(tmp_path).enrolled() == []
    (tmp_path / "petlibro.json").write_text(json.dumps({"devices": {"X": 5, SERIAL: {"username": "u"}}}))
    assert make(tmp_path).enrolled() == []


def test_the_internal_service_needs_its_per_start_credential():
    p, q = make(), make()
    assert p.authenticate(INTERNAL_CLIENT_ID, INTERNAL_USER, p.internal_password)[0]
    assert not p.authenticate(INTERNAL_CLIENT_ID, INTERNAL_USER, "guess")[0]
    assert not p.authenticate(INTERNAL_CLIENT_ID, INTERNAL_USER, q.internal_password)[0]
    assert not p.authenticate(INTERNAL_CLIENT_ID, "", "")[0]


def test_a_device_may_publish_only_its_own_post_topics():
    p = make()
    ok = p.topic_allowed
    assert ok(SERIAL, f"dl/PLWF106/{SERIAL}/device/heart/post", "publish")
    assert not ok(SERIAL, f"dl/PLWF106/{SERIAL}/device/service/sub", "publish")
    assert not ok(SERIAL, f"dl/PLWF106/{OTHER}/device/heart/post", "publish")
    assert not ok(SERIAL, f"dl/PLWF116/{SERIAL}/device/heart/post", "publish")
    assert not ok(SERIAL, f"dl/PLWF106/{SERIAL}/device/+/post", "publish")
    assert not ok(SERIAL, "localpaw/anything", "publish")


def test_a_device_may_subscribe_only_to_its_own_sub_topics():
    ok = make().topic_allowed
    assert ok(SERIAL, f"dl/PLWF106/{SERIAL}/device/+/sub", "subscribe")
    assert ok(SERIAL, f"dl/PLWF106/{SERIAL}/device/service/sub", "subscribe")
    assert ok(SERIAL, f"dl/PLWF106/{SERIAL}/device/#", "subscribe")
    assert not ok(SERIAL, f"dl/PLWF106/{SERIAL}/device/+/post", "subscribe")
    assert not ok(SERIAL, f"dl/PLWF106/{OTHER}/device/+/sub", "subscribe")
    assert not ok(SERIAL, "dl/+/+/device/+/sub", "subscribe")
    assert not ok(SERIAL, "#", "subscribe")
    assert not ok(SERIAL, "dl/PLWF106/#", "subscribe")


def test_delivery_to_a_device_is_limited_to_sub_topics_of_its_own():
    ok = make().topic_allowed
    assert ok(SERIAL, f"dl/PLWF106/{SERIAL}/device/service/sub", "receive")
    assert not ok(SERIAL, f"dl/PLWF106/{SERIAL}/device/service/post", "receive")
    assert not ok(SERIAL, f"dl/PLWF106/{OTHER}/device/service/sub", "receive")


def test_the_internal_service_may_do_anything():
    p = make()
    assert all(p.topic_allowed(INTERNAL_CLIENT_ID, t, a) for t in ("dl/+/+/device/+/post", "x/y")
               for a in ("publish", "subscribe", "receive"))
