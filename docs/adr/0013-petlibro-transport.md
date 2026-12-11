# ADR-0013 — Petlibro: how the devices reach LocalPaw

Status: **accepted**, first hardware run 2026-12-07 and 2026-12-08 (see "What the first hardware run showed"). The
dedicated broker, the router redirect, enrolment, readings, Home Assistant entities and pump and light controls are built
and confirmed on one Dockstream 2 Cordless; proxy mode, existing-broker mode and feeders are not; history holds a fountain's water and battery readings (3.21.0), fixture-tested only. It turns Phase 4 of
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

## The owner's set-up (2026-12-07)

The Dockstream 2 runs today through `petlibro-local`: the DNS name `mqtt.us.petlibro.com` is overridden to the
Home Assistant address, so the device lands on the **Mosquitto** add-on, and its internet access is **blocked**
at the router. The owner wants the device to connect to **LocalPaw's own MQTT** instead, so that LocalPaw
replaces that add-on, and wants a **proxy mode like PetKit's**: the device's conversation relayed to the real
cloud and back, redacted so the cloud cannot override anything. That reverses two things the first draft of
this ADR said (existing-broker mode first; LocalPaw never contacts Petlibro's cloud), and both are corrected
below.

## Decision

1. **A dedicated Petlibro broker inside LocalPaw (first).** A *second* embedded broker instance, with its own
   listener, its own authentication and its own topic namespace, separate from the PetKit broker. PetKit's
   authentication and listeners are untouched, and a Petlibro client can never see a PetKit topic or the
   reverse (brand isolation by construction, not by a shared plugin deciding per client id). Both start and
   stop under the one application lifecycle.
2. **It accepts only an enrolled serial.** Enrolment is explicit, authenticated, time-limited and scoped to
   the expected serial; the device's own username and password are learned at that first connection, stored
   with restricted permissions, never logged and never returned to the browser. Adding or removing a device
   never restarts the broker (a restart reboots the devices; see below).
3. **Proxy mode, opt-in and panel-only, like PetKit's.** With it on, LocalPaw opens an upstream MQTT
   connection to the real Petlibro broker **on the device's behalf** (the device itself stays blocked from the
   internet), using the device's own client id and credentials, and relays both ways through redaction.
   Without it, LocalPaw plays the cloud's part itself and contacts nothing. The same rules as PetKit's proxy
   mode apply: never hand the device an upstream credential, server address or firmware; redaction is
   keyed on content, not on topic (so a hostile field is caught on a topic nobody expected it on); an
   unreachable, slow or refusing upstream falls back to the local answer, because a device left without a
   reply misbehaves; only *blocked* rules are persisted. Specifically expected to be blocked: the server list
   in `DEVICE_CONFIG_SYNC`, anything on the `ota` channel, and any address or credential field. Its second use
   is **learning**: it shows what the real cloud sends and replies, which is how the gaps in
   `protocols/petlibro.md` get closed from evidence instead of guesses.
4. **Existing-broker mode (second).** For anyone who already runs a broker the devices use, LocalPaw can be a
   client of it instead (subscribe to `dl/#`). No port to claim and no change for the devices, which suits
   installs that cannot or will not move a port. Built after 1 to 3; the same adapter sits on either.

The adapter does not know which of the two links is under it.

### How the devices reach the dedicated broker

DNS names a host, never a port, and the devices dial **1883**, which on Home Assistant OS is Mosquitto's. The
dedicated broker therefore listens on its own port (a new add-on port, unmapped by default, like the PetKit
plain listener), and something has to carry the device's 1883 traffic there. The options, in order of how
little they disturb:

- **A source-based redirect at the router** for the device (`-s <device-ip> -p tcp --dport 1883 -j DNAT --to
  <HA address>:<LocalPaw port>`), which the owner's router, already blocking the device's internet, can
  express. Mosquitto and every other client stay as they are. The reference project documents the same rule
  for firmware that ignores DNS. **Caveat found while building the wizard (2026-12-07):** the rule only sees
  traffic that crosses the router. A DNS override that points `mqtt.us.petlibro.com` at an address on the
  device's own network (the current set-up) makes the device talk to Home Assistant's port 1883 directly, so
  the override has to go and the device has to resolve the real name (or dial its cached address) so that its
  traffic leaves through the gateway, where the rule catches it. The wizard and the documentation say so.
- **Move Mosquitto's published port** off 1883 and give 1883 to LocalPaw. Add-ons reach `core-mosquitto:1883`
  on the internal network regardless, but any LAN client of Mosquitto on the host's 1883 must be updated.
- **A dedicated address** for LocalPaw on the LAN. Heaviest; not assumed to work everywhere.

LocalPaw never changes a router or DNS record itself; the wizard explains the rule, verifies the device really
arrives on the new port, and only then suggests blocking the internet (the owner already has).

### What stays fixed

- **Never restart a broker a Petlibro device is connected to**, and never ask the user to. (A restart reboots
  the devices, and a feeder can come back with a wrong clock and feed twice.) The reference project's
  credential capture, which stops and restarts Mosquitto, is the part **not** carried over.
- **No unauthenticated listener and no internet exposure.** Plain-text devices belong on a trusted network.
- **Commands go through the shared delivery path** (`core` command request and receipt, per-device
  serialisation, an expiry on actuators). A dispensing, lid or plate command is **never** retried, and a
  value the device mishandles (a plate outside 1 to 3) cannot be expressed.
- **A command that arrives from the cloud through the proxy is treated as untrusted input**: it is relayed
  only if redaction passes it, it is recorded, and it never bypasses the same actuator rules.
- **Identity.** A Petlibro device is `manufacturer="petlibro"`, native id = its serial number; its local
  numeric id, Home Assistant unique ids and topics are new and stay stable once issued. PetKit ids, topics
  and paths do not change.
- **A device speaks to one broker.** The registry records which link a device was enrolled through.
- **Models are graded.** The Dockstream 2 (PLWF106) is the first target and the only one the owner can test;
  the One RFID (PLAF301) follows; every other model stays opt-in and `reported` until someone with the
  hardware confirms it. The Polar never runs unattended.
- **Code reuse.** Protocol handling is written against `protocols/petlibro.md`, with the reference project's
  handlers as the source of truth for behaviour. Anything adapted carries its MIT notice (THIRD_PARTY.md), a
  header naming the source file and commit, and its own fixtures.

## Why a second broker instance, not the PetKit one

Isolation and safety. PetKit's broker authenticates by a per-device signature on TLS and routes by that
identity; Petlibro's is a weak shared password on plain text. Putting both behind one authentication plugin
means one plugin deciding, from a client id that is only a hint, which rules apply, and one mistake would let
a Petlibro client reach PetKit topics or weaken PetKit's check. Two instances cost one more listener and make
the separation structural. (The master specification asks for exactly this if sharing cannot be proven safe.)

## What the first hardware run showed (2026-12-07 and 2026-12-08)

On a Dockstream 2 Cordless (serial prefix WF04, firmware 0.3.61), behind a UniFi gateway. The decisions above held;
four facts the notes did not have:

1. **The device speaks MQTT 3.1** (`MQIsdp`), which amqtt refuses. The Petlibro port is therefore a small front
   door (`frontdoor.py`) that rewrites the first packet to 3.1.1 and relays the rest; the broker listens on loopback
   only. PetKit's broker is not behind it and stays strict.
2. **Host port 1884 is the Mosquitto add-on's**, so a redirect aimed there reached Mosquitto. The default is 18830.
3. **The device connects with a persistent session, twice, and does not subscribe again** (details in the protocol
   notes). The front door asks for a clean session on every device connection and the broker subscribes the device
   to its own command topics. Without this the commands were published and never delivered.
4. **A redirect on a same-network device needs a Masquerade rule as well**, and a paused DNS override has to stay
   paused: if the name resolves to the Home Assistant address the device never crosses the gateway and the redirect
   never sees it. Both cost time on the first run and are in the add-on documentation.

Enrolment learns the device's own login once, it survives a LocalPaw restart, and the fountain reconnects by itself
without re-enrolment or a reboot (the open question about a restart is answered for this model).

## Open questions

- ~~Port topology for the owner~~ **Decided 2026-12-07: a source-based router redirect** of the Dockstream's
  port-1883 traffic to LocalPaw's Petlibro port. Mosquitto and every other client stay as they are. The
  exact rule depends on the owner's router, which the wizard's guidance covers generically.
- ~~Whether a Petlibro device keeps working while LocalPaw restarts~~ **Answered (Dockstream 2 Cordless):** it
  reconnects by itself within about a minute; whether it falls back to a cached cloud address with its internet open
  was not tested on purpose.
- Whether `ATTR_PUSH_EVENT` must be echoed for the fountain (the reference says it works without).
- Which cloud-originated messages exist beyond `DEVICE_CONFIG_SYNC`, `FEEDING_PLAN_SERVICE` and the commands:
  proxy mode's learning is how this gets answered, before any redaction rule is called complete.
- Whether the real broker accepts a connection with the device's credentials from a different address while
  the device itself is blocked; expected, to be confirmed.

## Delivery order

1. **This ADR, the protocol notes and THIRD_PARTY.md** (P4.1, documentation).
2. A **simulated Dockstream 2 and the dedicated broker**, fixture-driven, no registry or Home Assistant yet:
   connect with a learned credential, `DEVICE_START_EVENT`, `NTP`, `ATTR_GET_SERVICE`, state decode, brand
   isolation tested against the PetKit broker, malformed and fragmented packets, no restart on enrol.
3. **Enrolment** (bounded, authenticated, scoped to a serial) and the **panel and API** for it, with the
   router rule explained by the wizard. Read-only on the owner's Dockstream 2 behind the redirect: telemetry,
   panel, Home Assistant discovery. Hardware check. The Petlibro tile in Add device stays disabled until then.
4. **Proxy mode** (observe first, **built in 3.19.0**; relay, **built in 3.20.0 as an allowlist for fountains only, feeders never**, both unverified against the real cloud) with fixtures for every blocked rule, then
   **controls** with command receipts, then the One RFID.
5. **Existing-broker mode**, then history integration for Petlibro. **History, readings slice (3.21.0, LPW-16):** water and battery go to the shared store under `("petlibro", serial)` with a local integer id issued once per serial from 2,000,000,000 up (`petlibro_history_ids.json`, never released); events wait for verified meanings.
