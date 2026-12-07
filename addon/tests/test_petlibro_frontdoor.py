"""The Petlibro front door: an MQTT 3.1 device (the Dockstream 2 Cordless) reaches a 3.1.1-only broker."""
import asyncio
import socket

import pytest

from localpaw.manufacturers.petlibro import broker as petlibro_broker
from localpaw.manufacturers.petlibro.frontdoor import start_frontdoor, upgrade_connect
from localpaw.manufacturers.petlibro.policy import Policy

SERIAL = "WF04010302AB61323F2F"


def s(text):
    raw = text.encode()
    return len(raw).to_bytes(2, "big") + raw


def connect(name=b"MQIsdp", level=3, client=SERIAL, user="dev", pw="pw", keepalive=60):
    body = len(name).to_bytes(2, "big") + name + bytes([level]) + bytes([0xC2]) + keepalive.to_bytes(2, "big")
    body += s(client) + s(user) + s(pw)
    assert len(body) < 128
    return bytes([0x10, len(body)]) + body


def test_a_31_connect_becomes_a_311_connect_with_everything_else_kept():
    up, version, client = upgrade_connect(connect())
    assert version == "3.1" and client == SERIAL
    assert up == connect(name=b"MQTT", level=4)


def test_a_311_connect_and_anything_else_pass_through_unchanged():
    ok = connect(name=b"MQTT", level=4)
    assert upgrade_connect(ok) == (ok, "3.1.1", SERIAL)
    for junk in (b"", b"\x30\x02ab", b"\x10\x05\x00", b"\x10\xff\xff\xff\xff\x01", b"GET / HTTP/1.1\r\n\r\n"):
        out, version, _ = upgrade_connect(junk)
        assert out == junk and version == ""


def test_a_truncated_31_connect_is_not_rewritten():
    full = connect()
    cut = full[:-5]
    assert upgrade_connect(cut)[0] == cut


def _free_port():
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        return sk.getsockname()[1]


@pytest.fixture
async def door():
    policy = Policy()
    broker = await petlibro_broker.start_broker(0, policy, bind="127.0.0.1")
    inner = next(iter(broker._servers.values())).instance.sockets[0].getsockname()[1]
    public = _free_port()
    server = await start_frontdoor(public, inner, bind="127.0.0.1")
    yield policy, public
    server.close()
    await server.wait_closed()
    await broker.shutdown()


async def _hello(port, packet):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(packet)
    await writer.drain()
    try:
        return await asyncio.wait_for(reader.read(4), 5)
    finally:
        writer.close()


async def test_a_31_device_enrols_through_the_front_door(door, caplog):
    policy, port = door
    policy.open_enrolment(SERIAL, 60)
    with caplog.at_level("INFO"):
        reply = await _hello(port, connect())
    assert reply == b"\x20\x02\x00\x00", "CONNACK, accepted"
    assert SERIAL in policy.enrolled()
    assert "MQTT 3.1" in caplog.text and SERIAL in caplog.text
    assert "pw" not in caplog.text.replace("password", "")


async def test_a_31_device_that_was_never_enrolled_is_still_refused(door):
    _, port = door
    reply = await _hello(port, connect())
    assert reply[:1] != b"\x20" or reply[3:4] != b"\x00"


async def test_a_311_device_works_too(door):
    policy, port = door
    policy.open_enrolment(SERIAL, 60)
    assert await _hello(port, connect(name=b"MQTT", level=4)) == b"\x20\x02\x00\x00"


async def test_a_stranger_that_sends_nothing_is_not_held_forever(door, monkeypatch):
    import localpaw.manufacturers.petlibro.frontdoor as fd
    monkeypatch.setattr(fd, "FIRST_PACKET_TIMEOUT", 0.2)
    _, port = door
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    assert await asyncio.wait_for(reader.read(1), 3) == b""
    writer.close()
