"""Pairing a collar to a One RFID without the Petlibro app (LPW-223, early beta). A fake feeder answers like the capture
(discovery on `service/post`, the add's acknowledgement on `system/post`, both echoing the `msgId`); nothing real is involved."""
import asyncio
import json

import pytest

from localpaw.manufacturers.petlibro import pairing
from localpaw.manufacturers.petlibro.pairing import Pairing
from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime

SERIAL = "AF06ABC1234BD0001"
TAG = "9820001234567"
OTHER = "9820009999999"


class Feeder:
    """Answers the pairing steps; every argument is a way for it to go wrong."""

    def __init__(self, pairing_ref, *, tags=(TAG,), read_code=0, ack_code=0, answers=True, read_after=0.0,
                 stop_fails=0, ack=True):
        self.p, self.tags, self.read_code, self.ack_code = pairing_ref, list(tags), read_code, ack_code
        self.answers, self.read_after, self.stop_fails, self.ack = answers, read_after, stop_fails, ack
        self.sent: list[tuple[str, str, dict]] = []

    async def send(self, serial, cmd, msg_id, **fields):
        self.sent.append((cmd, msg_id, fields))
        if cmd == pairing.STOP:
            if self.stop_fails:
                self.stop_fails -= 1
                return False
            return True
        if self.answers:
            if cmd == pairing.DISCOVER:
                asyncio.get_running_loop().call_later(
                    self.read_after, self.p.on_reply, serial,
                    {"cmd": cmd, "msgId": msg_id, "code": self.read_code, "rfids": self.tags})
            elif cmd == pairing.ADD and self.ack:
                asyncio.get_running_loop().call_later(
                    0, self.p.on_reply, serial, {"cmd": cmd, "msgId": msg_id, "code": self.ack_code})
        return True

    def cmds(self):
        return [c for c, _, _ in self.sent]


def make(owner=None, link=None, **feeder_kw):
    holder = {}
    linked = []

    async def default_link(pet_id, tag):
        linked.append((pet_id, tag))
        return {"pet_linked": True}

    async def send(serial, cmd, msg_id, **fields):
        return await holder["feeder"].send(serial, cmd, msg_id, **fields)
    p = Pairing(send, link or default_link, lambda tag: (owner or {}).get(tag),
                discover_timeout=0.4, ack_timeout=0.4, stop_timeout=0.2)
    holder["feeder"] = Feeder(p, **feeder_kw)
    return p, holder["feeder"], linked


async def finished(p, serial=SERIAL, seconds=3.0):
    for _ in range(int(seconds / 0.01)):
        if not p._attempts[serial].running:
            return p.status(serial)
        await asyncio.sleep(0.01)
    raise AssertionError("the pairing did not finish")


async def test_a_collar_is_discovered_added_with_one_tag_and_stopped_with_the_adds_msg_id_then_linked():
    p, feeder, linked = make()
    p.start(SERIAL, 7)
    got = await finished(p)
    assert got["state"] == "done" and got["tag"] == TAG and got["pet_linked"] is True
    assert feeder.cmds() == [pairing.DISCOVER, pairing.ADD, pairing.STOP]
    add = feeder.sent[1]
    assert add[2] == {"rfids": [TAG]}, "exactly one tag: two left only the last working"
    assert feeder.sent[2][1] == add[1] != feeder.sent[0][1], "STOP reuses the add's msgId; discovery had its own"
    assert linked == [(7, TAG)]


async def test_pairing_without_a_pet_links_nothing_and_still_pairs():
    p, feeder, linked = make()
    p.start(SERIAL, None)
    got = await finished(p)
    assert got["state"] == "done" and got["pet_linked"] is False and linked == []


async def test_no_collar_in_time_ends_with_a_message_and_stop():
    p, feeder, _ = make(answers=False)
    p.start(SERIAL, 7)
    got = await finished(p)
    assert got["state"] == "failed" and "No collar" in got["message"]
    assert feeder.cmds() == [pairing.DISCOVER, pairing.STOP]


@pytest.mark.parametrize("kw", [
    {"tags": ()}, {"tags": ("abc",)}, {"tags": ("12345",)}, {"tags": (TAG, OTHER)}, {"tags": (7,)}, {"read_code": 1},
    {"read_code": True}, {"read_code": "0"}])
async def test_a_bad_or_ambiguous_read_is_refused_and_nothing_is_added(kw):
    p, feeder, _ = make(**kw)
    p.start(SERIAL, 7)
    got = await finished(p)
    assert got["state"] == "failed"
    assert pairing.ADD not in feeder.cmds() and feeder.cmds()[-1] == pairing.STOP


async def test_the_same_tag_read_twice_is_one_collar():
    p, feeder, _ = make(tags=(TAG, TAG))
    p.start(SERIAL, 7)
    assert (await finished(p))["state"] == "done"


async def test_an_answer_for_another_request_or_command_never_confirms_this_one():
    p, feeder, _ = make(answers=False)
    p.start(SERIAL, 7)
    await asyncio.sleep(0.05)
    msg_id = feeder.sent[0][1]
    p.on_reply(SERIAL, {"cmd": pairing.DISCOVER, "msgId": "an-older-attempt", "code": 0, "rfids": [TAG]})
    p.on_reply(SERIAL, {"cmd": pairing.ADD, "msgId": msg_id, "code": 0, "rfids": [TAG]})
    p.on_reply("AF06OTHER", {"cmd": pairing.DISCOVER, "msgId": msg_id, "code": 0, "rfids": [TAG]})
    p.on_reply(SERIAL, {"cmd": pairing.DISCOVER, "msgId": 5, "code": 0, "rfids": [TAG]})
    await asyncio.sleep(0.05)
    assert p.status(SERIAL)["state"] == "waiting"
    p.on_reply(SERIAL, {"cmd": pairing.DISCOVER, "msgId": msg_id, "code": 0, "rfids": [TAG]})
    for _ in range(100):
        if pairing.ADD in feeder.cmds():
            break
        await asyncio.sleep(0.01)
    add_id = next(m for c, m, _ in feeder.sent if c == pairing.ADD)
    p.on_reply(SERIAL, {"cmd": pairing.ADD, "msgId": msg_id, "code": 0})  # the discovery's id is not the add's
    p.on_reply(SERIAL, {"cmd": pairing.ADD, "msgId": add_id, "code": 0})
    assert (await finished(p))["state"] == "done"


@pytest.mark.parametrize("ack_code, words", [(1, "refused"), (True, "did not confirm"), ("0", "did not confirm")])
async def test_an_add_the_feeder_refused_or_answered_oddly_is_not_a_pairing(ack_code, words):
    p, feeder, linked = make(ack_code=ack_code)
    p.start(SERIAL, 7)
    got = await finished(p)
    assert got["state"] == "failed" and words in got["message"] and linked == []


async def test_an_add_the_feeder_never_answers_says_it_is_not_known_whether_it_paired():
    p, feeder, linked = make(ack=False)
    p.start(SERIAL, 7)
    got = await finished(p)
    assert got["state"] == "failed" and "not known" in got["message"] and linked == []


async def test_a_collar_another_pet_owns_is_refused_before_anything_is_added():
    p, feeder, linked = make(owner={TAG: {"id": 9, "name": "Misty"}})
    p.start(SERIAL, 7)
    got = await finished(p)
    assert got["state"] == "failed" and "Misty" in got["message"]
    assert pairing.ADD not in feeder.cmds() and feeder.cmds()[-1] == pairing.STOP and linked == []


async def test_a_collar_the_chosen_pet_already_owns_pairs_again():
    p, _, linked = make(owner={TAG: {"id": 7, "name": "Misty"}})
    p.start(SERIAL, 7)
    assert (await finished(p))["state"] == "done" and linked == [(7, TAG)]


async def test_a_second_pairing_is_busy_until_the_first_has_finished_and_sent_its_stop():
    p, feeder, _ = make(answers=False)
    p.start(SERIAL, 7)
    with pytest.raises(pairing.Busy):
        p.start(SERIAL, 7)
    await finished(p)
    p.start(SERIAL, 7)  # free again


async def test_stop_is_tried_twice_and_the_attempt_runs_until_it_has_been():
    p, feeder, _ = make(answers=False, stop_fails=1)
    p.start(SERIAL, 7)
    got = await finished(p)
    assert got["state"] == "failed" and feeder.cmds().count(pairing.STOP) == 2
    assert feeder.sent[-1][1] == feeder.sent[-2][1], "both with the same msgId"


async def test_a_cancel_while_waiting_ends_it_with_a_stop_and_names_its_attempt():
    p, feeder, _ = make(answers=False)
    view = p.start(SERIAL, 7)
    with pytest.raises(pairing.NotFound):
        p.cancel(SERIAL, "someone-elses")
    p.cancel(SERIAL, view["attempt"])
    got = await finished(p)
    assert got["state"] == "cancelled" and feeder.cmds() == [pairing.DISCOVER, pairing.STOP]
    with pytest.raises(pairing.NotFound):
        p.cancel(SERIAL, view["attempt"])


async def test_a_cancel_is_too_late_once_the_collar_is_being_paired():
    p, feeder, _ = make(ack=False)
    view = p.start(SERIAL, 7)
    for _ in range(100):
        if p.status(SERIAL)["state"] == "pairing":
            break
        await asyncio.sleep(0.01)
    with pytest.raises(pairing.TooLate):
        p.cancel(SERIAL, view["attempt"])
    await finished(p)


async def test_a_failing_link_does_not_undo_a_pairing_the_feeder_confirmed():
    async def link(pet_id, tag):
        return {"pet_linked": False, "pet_note": "save_failed"}
    p, _, _ = make(link=link)
    p.start(SERIAL, 7)
    got = await finished(p)
    assert got["state"] == "done" and got["pet_note"] == "save_failed"


async def test_stopping_the_add_on_ends_a_waiting_pairing_with_a_stop():
    p, feeder, _ = make(answers=False)
    p.start(SERIAL, 7)
    await asyncio.sleep(0.05)
    await p.close()
    assert feeder.cmds()[-1] == pairing.STOP and p.status(SERIAL)["state"] == "failed"


def test_a_tag_is_six_to_twenty_ascii_digits():
    assert all(pairing.valid_tag(t) for t in ("123456", "9" * 20, TAG))
    assert not any(pairing.valid_tag(t) for t in ("12345", "9" * 21, "12a456", "１２３４５６", 123456, None, ""))


# ---- the runtime's checks, and the service wiring ------------------------------------------------------------------

class Registry:
    def __init__(self, pets):
        self.pets = pets
        self.updated = []

    async def all(self):
        return self.pets

    async def update(self, pet_id, **fields):
        self.updated.append((pet_id, fields))
        for p in self.pets:
            if p["id"] == pet_id:
                p.update(fields)


def runtime(tmp_path, pets=()):
    rt = PetlibroRuntime(str(tmp_path), 0, True, "UTC")
    rt.policy.open_enrolment(SERIAL)
    rt.policy.authenticate(SERIAL, "u", "p")
    rt.attach_pets(Registry([dict(p) for p in pets]))
    return rt


def online(rt, serial=SERIAL):
    import time
    from localpaw.manufacturers.petlibro.service import DeviceState
    rt.service.devices[serial] = DeviceState(serial, "PLAF301", online=True, last_seen=time.time())


async def test_only_an_enrolled_online_one_rfid_with_a_known_pet_can_start(tmp_path):
    rt = runtime(tmp_path, [{"id": 7, "name": "Misty", "links_json": "[]"}])
    with pytest.raises(pairing.PairingError, match="offline"):
        await rt.pair_collar(SERIAL, 7)
    online(rt)
    with pytest.raises(pairing.PairingError, match="Unknown pet"):
        await rt.pair_collar(SERIAL, 99)
    with pytest.raises(pairing.PairingError, match="Unknown pet"):
        await rt.pair_collar(SERIAL, "7")
    rt.policy.open_enrolment("AF01ABC1234BD0001")
    rt.policy.authenticate("AF01ABC1234BD0001", "u", "p")
    online(rt, "AF01ABC1234BD0001")
    with pytest.raises(pairing.PairingError, match="only available"):
        await rt.pair_collar("AF01ABC1234BD0001", 7)  # a Granary
    sent = []

    async def publish(topic, payload):
        sent.append(json.loads(payload))
    rt.service.attach_publisher(publish)
    assert (await rt.pair_collar(SERIAL, 7))["state"] == "waiting"
    await asyncio.sleep(0.05)
    assert sent[0]["cmd"] == pairing.DISCOVER
    await rt.pairing.close()


async def test_a_confirmed_pairing_adds_a_petlibro_link_to_the_pet_and_keeps_its_other_links(tmp_path):
    other = {"manufacturer": "tuya", "ref": "group-1", "label": ""}
    rt = runtime(tmp_path, [{"id": 7, "name": "Misty", "links_json": json.dumps([other])}])
    got = await rt._link_collar(7, TAG)
    assert got == {"pet_linked": True}
    links = json.loads(rt.pet_registry.pets[0]["links_json"])
    assert other in links and {"manufacturer": "petlibro", "ref": TAG, "label": "Paired from LocalPaw"} in links
    assert rt.pet_tags[TAG]["id"] == 7
    assert await rt._link_collar(7, TAG) == {"pet_linked": True} and len(rt.pet_registry.updated) == 1, "no duplicate"


async def test_a_tag_another_pet_took_meanwhile_or_a_pet_removed_is_not_linked(tmp_path):
    rt = runtime(tmp_path, [{"id": 9, "name": "Rex", "links_json": json.dumps(
        [{"manufacturer": "petlibro", "ref": TAG, "label": ""}])}, {"id": 7, "name": "Misty", "links_json": "[]"}])
    assert await rt._link_collar(7, TAG) == {"pet_linked": False, "pet_note": "tag_taken"}
    assert await rt._link_collar(5, OTHER) == {"pet_linked": False, "pet_note": "pet_removed"}


async def test_the_services_reply_hook_hears_a_pairing_answer_on_either_channel_and_a_bad_cmd_never_raises():
    from datetime import timezone
    from localpaw.manufacturers.petlibro import protocol
    from localpaw.manufacturers.petlibro.service import Service
    svc = Service(timezone.utc)
    heard = []
    svc.on_pairing_reply = lambda serial, msg: heard.append((serial, msg["cmd"]))
    for channel in ("service", "system"):
        await svc.handle(protocol.topic("PLAF301", SERIAL, channel, "post"),
                         json.dumps({"cmd": pairing.ADD, "msgId": "m", "code": 0}).encode())
    await svc.handle(protocol.topic("PLAF301", SERIAL, "service", "post"), json.dumps({"cmd": ["x"]}).encode())
    assert heard == [(SERIAL, pairing.ADD), (SERIAL, pairing.ADD)]
