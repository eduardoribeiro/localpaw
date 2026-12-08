"""The Petlibro port's front door: it lets an MQTT 3.1 device talk to a broker that only speaks 3.1.1.

The first hardware test showed a Dockstream 2 Cordless opening with the protocol name `MQIsdp` and level 3 (MQTT
3.1), which amqtt refuses ("Incorrect protocol name"). The two versions differ, for a CONNECT, only in that name
and level byte; everything after it (the CONNACK, publish, subscribe, ping) is the same on the wire. So this
reads the first packet, and when it is a 3.1 CONNECT rewrites those two fields, then relays bytes both ways to
the real broker on loopback. Anything else is passed through untouched.

It exists for the Petlibro broker only. PetKit's broker is not behind it and keeps amqtt's strict check.
"""
from __future__ import annotations

import asyncio
import logging

log = logging.getLogger(__name__)

#: The first packet is a CONNECT, a few dozen bytes. Anything bigger than this is not one of ours.
MAX_FIRST_PACKET = 2048
FIRST_PACKET_TIMEOUT = 10.0
CONNECT = 0x10


def _remaining_length(n: int) -> bytes:
    out = bytearray()
    while True:
        byte, n = n % 128, n // 128
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def upgrade_connect(packet: bytes) -> tuple[bytes, str, str]:
    """Rewrite an MQTT 3.1 CONNECT as 3.1.1 and ask for a clean session. Returns `(packet, protocol, client_id)`.

    The clean session is deliberate. The Dockstream 2 Cordless connects with a persistent session and reconnects
    while its old connection is still open; amqtt's takeover of a persistent session then stops delivering to
    the new connection, so commands were published and never arrived. A fresh session per connection (the
    broker subscribes the device on its behalf, see `broker.py`) also means a command queued while a device was
    away is never delivered later, which is what an actuator needs.

    `packet` is a whole first packet, fixed header included. A packet that is not a 3.1 CONNECT (or is malformed)
    comes back unchanged, with an empty protocol, so the real broker decides what to do with it.
    """
    try:
        if not packet or packet[0] != CONNECT:
            return packet, "", ""
        i, shift, length = 1, 0, 0
        while True:
            byte = packet[i]
            length |= (byte & 0x7F) << shift
            i += 1
            shift += 7
            if not byte & 0x80:
                break
            if shift > 21:
                return packet, "", ""
        body = packet[i:]
        if len(body) != length:
            return packet, "", ""
        name_len = int.from_bytes(body[0:2], "big")
        name = body[2:2 + name_len]
        level = body[2 + name_len]
        rest = body[3 + name_len:]
        # rest: connect flags (1), keep alive (2), then the client id as a length-prefixed string
        cid_len = int.from_bytes(rest[3:5], "big")
        client_id = rest[5:5 + cid_len].decode("utf-8", "replace")
        clean = bytes([rest[0] | 0x02]) + rest[1:]
        if name == b"MQIsdp" and level == 3:
            new_body = b"\x00\x04MQTT\x04" + clean
            return bytes([CONNECT]) + _remaining_length(len(new_body)) + new_body, "3.1", client_id
        if name == b"MQTT":
            new_body = body[:3 + name_len] + clean
            return bytes([CONNECT]) + _remaining_length(len(new_body)) + new_body, "3.1.1", client_id
        return packet, "", client_id
    except (IndexError, ValueError):
        return packet, "", ""


async def _read_first_packet(reader: asyncio.StreamReader) -> bytes:
    first = await reader.readexactly(1)
    raw, length, shift = first, 0, 0
    while True:
        byte = (await reader.readexactly(1))[0]
        raw += bytes([byte])
        length |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            break
        if shift > 21:
            raise ValueError("bad remaining length")
    if length > MAX_FIRST_PACKET:
        raise ValueError("first packet too large")
    return raw + await reader.readexactly(length)


async def _pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
    try:
        while data := await src.read(4096):
            dst.write(data)
            await dst.drain()
    except (ConnectionError, asyncio.IncompleteReadError, OSError):
        pass
    finally:
        try:
            dst.close()
        except OSError:
            pass


async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, target_host: str, target_port: int) -> None:
    peer = writer.get_extra_info("peername")
    address = f"{peer[0]}:{peer[1]}" if peer else "unknown"
    upstream_writer = None
    try:
        try:
            first = await asyncio.wait_for(_read_first_packet(reader), FIRST_PACKET_TIMEOUT)
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ValueError, ConnectionError, OSError) as exc:
            log.info("Petlibro port: %s sent no usable first packet (%s)", address, type(exc).__name__)
            return
        first, version, client_id = upgrade_connect(first)
        log.info("Petlibro port: a connection from %s as %r%s", address, client_id,
                 " (speaks MQTT 3.1, upgraded)" if version == "3.1" else
                 "" if version == "3.1.1" else " (not an MQTT CONNECT)")
        up_reader, upstream_writer = await asyncio.open_connection(target_host, target_port)
        upstream_writer.write(first)
        await upstream_writer.drain()
        await asyncio.gather(_pipe(reader, upstream_writer), _pipe(up_reader, writer))
    except (ConnectionError, OSError) as exc:
        log.warning("Petlibro port: could not relay %s to the broker: %s", address, exc)
    finally:
        for w in (writer, upstream_writer):
            if w is not None:
                try:
                    w.close()
                except OSError:
                    pass


async def start_frontdoor(listen_port: int, target_port: int, bind: str = "0.0.0.0",
                          target_host: str = "127.0.0.1") -> asyncio.base_events.Server:
    """Listen on `listen_port` and relay to the broker at `target_host:target_port`."""
    return await asyncio.start_server(lambda r, w: _handle(r, w, target_host, target_port), bind, listen_port)
