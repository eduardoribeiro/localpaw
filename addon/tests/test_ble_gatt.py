"""The direct link's protocol layer: frames, secrets, the handshake, requests."""
import asyncio
import struct

import pytest

from localpaw.devices.ble.framing import raw_ble_frame, build_ble_frame, _ble_decode_data, _ble_unframe
from localpaw.devices.ble.gatt import (
    CMD_TIME_SYNC, CMD_VERIFY, AuthRejected, Frame, FrameAssembler, GattSession, LinkTimeout,
    PETKIT_EPOCH_OFFSET, secret_candidates, time_sync_payload,
)


def frame(cmd, data=b"", ftype=2, seq=0):
    return raw_ble_frame(cmd, seq, data, ftype)


# --- frames -------------------------------------------------------------------------------------------

def test_the_raw_frame_is_the_documented_layout():
    assert frame(86, b"\x01\x02", ftype=1, seq=7) == bytes.fromhex("fafcfd5601070200" "0102" "fb")


def test_the_relay_encoding_is_still_the_same_frame():
    raw = raw_ble_frame(220, 3, b"\x01\x02")
    decoded = _ble_decode_data(build_ble_frame(220, 3, b"\x01\x02"))
    assert decoded == raw and _ble_unframe(decoded) == (220, b"\x01\x02")


def test_assembler_joins_fragments_of_one_frame():
    whole = frame(210, bytes(range(26)))
    asm = FrameAssembler()
    got = []
    for i in range(0, len(whole), 7):
        got += asm.feed(whole[i:i + 7])
    assert got == [Frame(210, 2, 0, bytes(range(26)))]


def test_assembler_splits_two_frames_in_one_notification_and_keeps_a_partial_third():
    a, b, c = frame(86, b"\x01"), frame(84, b"\x01"), frame(230, b"x" * 30)
    asm = FrameAssembler()
    got = asm.feed(a + b + c[:10])
    assert [f.cmd for f in got] == [86, 84]
    assert [f.cmd for f in asm.feed(c[10:])] == [230]


def test_assembler_resynchronises_after_garbage_and_a_bad_trailer():
    good = frame(210, b"\x05")
    bad = bytearray(frame(211, b"\x09")); bad[-1] = 0x00  # trailer wrong
    asm = FrameAssembler()
    got = asm.feed(b"\x00\x11\x22" + bytes(bad) + good)
    assert [f.cmd for f in got] == [210]


def test_assembler_ignores_an_absurd_length():
    asm = FrameAssembler()
    assert asm.feed(bytes.fromhex("fafcfd0102 03ffff") + frame(210, b"\x01")) [0].cmd == 210


# --- secrets and time ----------------------------------------------------------------------------------

def test_no_secret_means_a_factory_fresh_accessory():
    assert secret_candidates("") == [bytes(8)]
    assert secret_candidates(None) == [bytes(8)]


def test_a_full_secret_is_one_candidate_and_a_short_one_is_padded_both_ways():
    assert secret_candidates("0011223344556677") == [bytes.fromhex("0011223344556677")]
    assert secret_candidates("aabbccddeeff") == [bytes.fromhex("aabbccddeeff0000"),
                                                  bytes.fromhex("0000aabbccddeeff"), b"aabbccdd"]


@pytest.mark.parametrize("bad", ["zz", "0011223344556677aa", "abc"])
def test_a_secret_that_is_not_usable_has_no_candidates(bad):
    assert secret_candidates(bad) == []


def test_time_sync_is_zero_then_seconds_since_2000_then_offset_plus_12():
    moment = PETKIT_EPOCH_OFFSET + 1_000_000
    p = time_sync_payload(moment, 2.0)
    assert p[0] == 0 and struct.unpack(">i", p[1:5])[0] == 1_000_000 and p[5] == 14 and len(p) == 6


# --- the session --------------------------------------------------------------------------------------

class FakeLink:
    """A link whose 'accessory' is a function from a written frame to the frames it answers with."""

    def __init__(self, responder, mtu_split=20):
        self.responder, self.split, self.written, self.closed = responder, mtu_split, [], False
        self._cb = None

    def set_notify(self, cb):
        self._cb = cb

    async def write(self, data):
        self.written.append(data)
        for out in self.responder(data):
            for i in range(0, len(out), self.split):
                self._cb(out[i:i + self.split])

    async def close(self):
        self.closed = True


def accessory(secret=bytes(8), pushes=()):
    def respond(written):
        cmd, seq, payload = written[3], written[5], written[8:-1]
        if cmd == CMD_VERIFY:
            return [frame(86, b"\x01" if payload == secret else b"\x00", seq=seq)]
        if cmd == CMD_TIME_SYNC:
            return [frame(84, b"\x01", seq=seq)]
        if cmd == 210:
            return [*[frame(c, d) for c, d in pushes], frame(210, bytes(range(12)), seq=seq)]
        return []
    return respond


async def test_verify_succeeds_with_the_right_secret_and_fails_with_the_wrong_one():
    s = GattSession(FakeLink(accessory(secret=b"\x01" * 8)))
    await s.verify(b"\x01" * 8)
    with pytest.raises(AuthRejected):
        await GattSession(FakeLink(accessory(secret=b"\x01" * 8))).verify(b"\x02" * 8)


async def test_a_reply_that_never_comes_is_a_timeout_not_a_hang():
    s = GattSession(FakeLink(lambda w: []), timeout=0.05)
    assert await s.request(210) is None
    with pytest.raises(LinkTimeout):
        await s.verify(bytes(8))


async def test_request_keeps_unsolicited_frames_aside_and_returns_the_answer():
    s = GattSession(FakeLink(accessory(pushes=[(230, b"push")])))
    reply = await s.request(210)
    assert reply.cmd == 210 and len(reply.data) == 12
    assert [f.cmd for f in s.take_pushed()] == [230] and s.take_pushed() == []


async def test_sequence_numbers_advance_and_wrap():
    link = FakeLink(accessory())
    s = GattSession(link, timeout=0.05)
    s._seq = 255
    await s.request(210)
    await s.request(210)
    assert [w[5] for w in link.written] == [255, 0]


async def test_listen_collects_what_the_accessory_sends_on_its_own():
    link = FakeLink(lambda w: [])
    s = GattSession(link)
    asyncio.get_running_loop().call_later(0.02, link._cb, frame(230, b"later"))
    await s.listen(0.2)
    assert [f.cmd for f in s.take_pushed()] == [230]
