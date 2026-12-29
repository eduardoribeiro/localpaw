# Bluetooth accessories through Home Assistant (early beta)

For a Bluetooth accessory (a CTW3 fountain, a W5) that a PetKit device cannot reach, or cannot write to. LocalPaw
asks **Home Assistant's own Bluetooth** (its adapters and ESPHome Bluetooth proxies) to carry the connection. It
works on a proxy Home Assistant already uses, which LocalPaw cannot share directly ([ADR-0015](adr/0015-bluetooth-routes.md):
a proxy answers only one client, and on a proxy Home Assistant uses, that client is Home Assistant).

**Status.** Built against fakes, **not yet run on hardware** (LPW-145). Please report what you see.

## Set it up

1. **Install the integration** with HACS: *HACS > Custom repositories >* `https://github.com/eduardoribeiro/localpaw`,
   category **Integration**, then install **LocalPaw Bluetooth** and restart Home Assistant.
2. *Settings > Devices & services > Add integration > LocalPaw Bluetooth* (one click, nothing to enter).
3. In the LocalPaw add-on options turn on **Use Home Assistant's Bluetooth** (`ble_homeassistant`) and restart it.
   The add-on signs in by itself. A changed `config.yaml` needs the Supervisor to re-read it: after updating, restart the
   Supervisor or reinstall the add-on once.
4. Set the accessory's transport to **direct** in the panel, as for any direct accessory.

Standalone (container, bare process): set `ble_homeassistant: true`, `ble_ha_url` (for example
`http://homeassistant.local:8123`) and `ble_ha_token`, a long-lived access token of an **administrator**
(`LOCALPAW_BLE_HOMEASSISTANT`, `LOCALPAW_BLE_HA_URL`, `LOCALPAW_BLE_HA_TOKEN` also work).

## What it does, and does not

- The integration is a **plain GATT pipe** (connect, write, notifications, disconnect, scan). It knows no PetKit
  frame, secret or handshake: those stay in LocalPaw, so the protocol still has one home.
- LocalPaw is a client of Home Assistant's WebSocket API; the integration adds four admin-only commands
  (`localpaw_ble/info`, `scan`, `open`, `write`). No port is opened and no second credential exists.
- Before connecting it waits for a fresh *connectable* advertisement, connects with the service cache and retries,
  pauses briefly after enabling notifications and refreshes the GATT cache once if the characteristic is missing
  (the habits that made the community integrations reliable).
- A LocalPaw that crashes or loses Home Assistant releases its links: they hang on the WebSocket.
- If it is the first backend configured, Home Assistant's Bluetooth is tried first, then any ESPHome proxies.

## When it does not work

LocalPaw says why in the accessory's card: the integration is not installed, the token is refused, or Home Assistant's
Bluetooth does not hear the accessory (bring a proxy closer; make sure no phone or other proxy holds it).
