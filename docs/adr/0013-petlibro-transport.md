# ADR-0013 — Petlibro: how the devices reach LocalPaw

Status: **proposed** (2026-12-07). Nothing here is built. It turns Phase 4 of
[the master specification](../LOCALPAW_MASTER_SPEC.md) into a decision about the one thing the PetKit work does
not answer for Petlibro: **which MQTT broker the devices connect to.** The protocol itself is in
[protocols/petlibro.md](../protocols/petlibro.md); the licence record is in [THIRD_PARTY.md](../../THIRD_PARTY.md).

## What is different from PetKit

| | PetKit | Petlibro (as reported) |
|---|---|---|
| Transport to the cloud | HTTP, then MQTT over TLS on 443, signed per device | **Plain MQTT on 1883**, username and password, no TLS |
| How a device is pointed at us | Provisioning over Bluetooth, or a DNS redirect plus our TLS listener | A **DNS override of `mqtt.us.petlibro.com`**, sometimes a source-based port redirect, ideally with its internet blocked |
| Credentials | Ours, handed to the device by our API | The device's own, shared per model and weak; the broker must accept them |
| Who listens on the port | LocalPaw's embedded broker (443; 1883 is internal) | Whatever answers `1883` at the address the device dials |

On Home Assistant OS **the Mosquitto add-on already owns host port 1883**, and LocalPaw's own broker is
deliberately not mapped to it (`config.yaml`: `1883/tcp: null`). A Petlibro device redirected to the Home
Assistant address therefore lands on Mosquitto, not on LocalPaw. The reference project works exactly that way:
the devices talk to Mosquitto, and the app is only a *client* of that broker.

## Decision

LocalPaw reaches Petlibro devices through a **transport-agnostic device link** with two implementations, built
in this order:

1. **Existing-broker mode (first).** LocalPaw connects, as an ordinary MQTT client with its own user, to the
   broker the devices already use, subscribes to `dl/#` and speaks the protocol from there. No port to
   claim, no DNS or router change, **no broker restart**, and it is the natural migration for anyone running
   the reference project today: stop that add-on, point LocalPaw at the same broker, and the devices never
   notice. It also works for Home Assistant Container, Core and standalone installs that run their own
   Mosquitto. Setting: a Petlibro broker address and credentials, defaulting to the Home Assistant broker's.
2. **Embedded-listener mode (second, off by default).** For installs with no broker, LocalPaw listens itself
   on a configurable port (1883 by default where it is free), accepts only an **enrolled** serial, and learns
   the device's credentials at the first connection inside a bounded, authenticated enrolment window. It
   never stops or restarts anything to do so.

Both modes feed the same adapter; the adapter does not know which one is under it.

### What stays fixed in either mode

- **Never restart a broker a Petlibro device is connected to**, and never ask the user to. Adding or
  removing a device must not restart one. (A restart reboots the devices, and a feeder can come back with a
  wrong clock and feed twice.) This is the reference project's biggest known sharp edge; the credential-capture
  step that stops and restarts Mosquitto is the part **not** carried over.
- **No unauthenticated listener and no internet exposure.** Plain-text devices belong on a trusted network;
  the wizard says so.
- **LocalPaw never contacts Petlibro's cloud.** Petlibro has no proxy or learning mode: LocalPaw plays the
  cloud's part itself (answers `NTP`, acknowledges events, asks for state), with the behaviours in the
  protocol notes. PetKit's "we ask only when a button is pressed" rule is moot, because nothing is asked.
- **Commands go through the shared delivery path** (`core` command request and receipt, per-device
  serialisation, an expiry on actuators). A dispensing, lid or plate command is **never** retried, and a
  value the device mishandles (a plate outside 1 to 3) cannot be expressed.
- **Identity.** A Petlibro device is `manufacturer="petlibro"`, native id = its serial number; local numeric
  ids, Home Assistant unique ids and topics for it are new and stay stable once issued. PetKit ids, topics and
  paths do not change.
- **A device speaks one broker.** The registry records which mode a device was enrolled through.
- **Models are graded.** The Dockstream 2 (PLWF106) is the first target and the only one the owner can test;
  the One RFID (PLAF301) follows; every other model stays opt-in and labelled `reported` until someone with
  the hardware confirms it. The Polar never runs unattended.
- **Code reuse.** Protocol handling is written against `protocols/petlibro.md` with the reference project's
  handlers as the source of truth for behaviour. Anything adapted carries its MIT notice (THIRD_PARTY.md), a
  header naming the source file and commit, and its own fixtures.

## Why not just embed a broker and be done

Because on the platform most users have, the port is taken, and a design that needs the user to move
Mosquitto, claim a second IP or add router rules before the first device appears is a worse first experience
than "point it at the broker you already have". The embedded listener stays on the roadmap for the installs
that need it, but it is the harder, riskier half (enrolment, ACLs, malformed-packet handling) and nothing in
the owner's setup needs it first.

## Open questions

- **The owner's current set-up** decides how much of mode 1 is a migration: which add-on and broker the
  Dockstream 2 uses today, what answers its DNS name, and whether its internet access is blocked.
- Whether a Petlibro device keeps working if LocalPaw (the client) restarts while the broker stays up. The
  reference reports it does; to confirm on the Dockstream 2.
- Whether `ATTR_PUSH_EVENT` must be echoed for the fountain (the reference says it works without).
- How device credentials are handed over in mode 1 when the user has never run the reference project: the
  broker needs a user the device will use, which only mode 2's enrolment can learn. Until mode 2 exists, mode 1
  asks for them (documented, with where they appear in a capture) rather than guessing.

## Delivery order

1. **This ADR, the protocol notes and THIRD_PARTY.md** (P4.1, documentation).
2. A fixture-driven **Petlibro device link and a simulated Dockstream 2** over MQTT: connect, `DEVICE_START_EVENT`,
   `NTP`, `ATTR_GET_SERVICE`, state decode. No registry or Home Assistant yet.
3. **Existing-broker mode, read-only** for the owner's Dockstream 2: telemetry in the panel and Home Assistant
   discovery, the pump and light not yet writable. Hardware check.
4. **Controls** with command receipts; then the One RFID; then history integration and the wizard path.
5. **Embedded-listener mode** with enrolment, only after the above is verified.
