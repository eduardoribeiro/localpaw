# ADR-0015 — Bluetooth accessories: through Home Assistant, the LocalPaw base, or the relay

Status: **proposed** (2026-12-10). Owner decision after the LPW-22 investigation. Route B is built as an early beta
(LPW-145, `custom_components/localpaw_ble` and `devices/ble/homeassistant.py`; see
[BLUETOOTH_HOME_ASSISTANT.md](../BLUETOOTH_HOME_ASSISTANT.md)), not yet run on hardware. Routes A and C are not.
Amends [ADR-0012](0012-direct-ble-transport.md): its premise that "Home Assistant is one client of [an ESPHome
proxy], LocalPaw can be another" is wrong for a proxy both use. Tracked as epic LPW-143 (ADR: LPW-144).

## Why ADR-0012's direct route fails on a shared proxy

An ESPHome Bluetooth proxy has **one subscriber**: the API client that last subscribed to Bluetooth
advertisements (`bluetooth_proxy.cpp`, `subscribe_api_connection`; ESPHome main, December 2026). The proxy sends
every connection result, GATT reply and notification **to that subscriber only** (`send_device_connection` and
the rest write to `api_connection_`, and with no subscriber they send nothing). Any other client can ask the
proxy to connect, and the radio will try, but the answer goes elsewhere. A new subscriber replaces the old one,
and the proxy then **drops every connection it holds** (`disconnect_all_connections_`).

On a proxy Home Assistant uses, Home Assistant is the subscriber. So:

* LocalPaw's connect is answered to Home Assistant, and LocalPaw reports `Timeout waiting for connect response`.
  The owner's logs: the ESP32 proxy (ESPHome 2026.11.2) failed 36 of 36 attempts, ever. A tablet app that
  speaks the ESPHome API succeeded 19 times, each time after LocalPaw had just listened through it, which made
  LocalPaw its subscriber. Once LocalPaw cached the address type and stopped listening, it never won it back.
* When LocalPaw *does* listen (`esphome.py` `_learn_type`, the wizard's Scan), it takes the proxy away from Home
  Assistant and cuts Home Assistant's own Bluetooth links. When it stops, nobody is subscribed. That is a bug
  whatever is decided here (LPW-142).

The two community integrations the owner used before (phldgmn/ha-petkit-ble, aavdberg/ha-petkit, both MIT) work
because they run **inside** Home Assistant and use its Bluetooth stack, which is the subscriber.

## Decision: three routes, in this order

**B. Through Home Assistant's Bluetooth (first class).** A small companion custom integration, `localpaw_ble`,
shipped in this repository and installed with HACS. It is a **plain GATT pipe**: connect to an address, write
bytes, deliver notifications, disconnect, and report the signal per proxy and why an address is unreachable. It
knows nothing about PetKit. Every PetKit frame, the secret, the handshake and the parsing stay in LocalPaw
(`devices/ble/gatt.py`, `events/codes.py`), so the protocol keeps one home. Home Assistant picks the proxy and the
slot, and the integration follows what made aavdberg's client reliable: wait (up to about 15 s) for a fresh
*connectable* advertisement before connecting, connect with `bleak-retry-connector` and the service cache, pause
briefly after enabling notifications, drop stale notifications, and refresh the GATT cache once if the notify
characteristic is missing.

LocalPaw gets a backend for it beside `ESPHomeBackend`, with the same `connect`/`scan`/`status`/`close` shape, so
`direct.py`, the retry schedule (LPW-136) and the panel do not change.

**How they talk.** LocalPaw is the **client of Home Assistant's WebSocket API**. The integration registers
admin-only commands (`localpaw_ble/connect`, `write`, `disconnect`, `info`) and a subscription for notifications
and connection state. As an add-on, LocalPaw reaches it at `ws://supervisor/core/websocket` with its Supervisor
token, which needs `homeassistant_api: true` in `config.yaml`. As a container or bare process, it uses a URL and
a long-lived access token the owner enters in Setup. This adds no listening port to LocalPaw and no second
credential to exchange, and HA's own authentication guards it. MQTT was rejected: it is optional, slower for a
request and reply, and a retained message could repeat a write.

**A. The LocalPaw base (when it exists).** A dedicated ESP32 under the fountain or feeder, running ESPHome with
load cells (`hx711`) and `bluetooth_proxy: active: true`, **not** added to Home Assistant as a Bluetooth proxy.
LocalPaw is then its subscriber for the whole session, so `ESPHomeBackend` works as ADR-0012 meant, and the same
board gives the water or food amount by weight (`docs/OPTIONAL_FOOD_RESERVE_SCALE.md`). It is the only direct
route for LocalPaw without Home Assistant. The owner has not built one, so it stays planned (LPW-148).
LocalPaw publishes example ESPHome configuration only and never builds or hosts firmware.

**C. The relay (through the parent PetKit device).** Unchanged. With an ESP32 parent (`DEVICE_TYPES_ESP32`: D3,
D4, D4S, T3, T4, the older feeders) it is **read-only**: readings arrive (event 53), but no write reaches the
accessory. The owner is told so where they choose it (LPW-147). With a Linux parent holding an MQTT session it
reads and writes (`relay_policy.py`).

**The direct ESPHome backend stays** for a proxy Home Assistant does not use (that is route A without the
scale). Until LPW-142 is fixed, the panel must say that a proxy shared with Home Assistant cannot carry
LocalPaw's connections.

## Always-connected mode (opt-in)

phldgmn's client holds one connection open, listens to notifications and reconnects at once after a drop. That
is offered for a direct route (B or A), **off by default**, switched on in Setup. Turning it on shows a warning
that it costs battery on a cordless fountain. The owner's fountain is always on mains, so for them it costs
nothing. A CTW3's state carries whether it runs on mains (`electric_status`), so the card can say so. It holds
one of the proxy's few slots for as long as it is on (LPW-146).

## Consequences

* Home Assistant users get a route that works on the proxies they already have, at the cost of installing one
  more component. LocalPaw must say plainly when it is missing.
* A LocalPaw without Home Assistant has a direct route only through a proxy Home Assistant does not use (route A),
  or the relay.
* The add-on asks for `homeassistant_api` access. That is a small, visible permission change, and the
  add-on's documentation says why.
* The protocol does not move: the integration can be tested with a fake and needs no PetKit knowledge.

## Unverified

* That a custom integration installed with HACS can register WebSocket commands that the Supervisor token is
  allowed to call (expected, since the Supervisor user is an administrator; to confirm on the owner's install).
* How long Home Assistant takes to hand over a connection through a busy proxy, and whether the CTW3 behaves
  differently through it than through the tablet.
* Battery cost of the always-connected mode on a cordless CTW3.
