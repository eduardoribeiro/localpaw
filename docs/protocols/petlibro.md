# Petlibro device protocol (working notes)

Status: **reported, not verified here** (2026-12-07). Everything below comes from the MIT-licensed
[smcneece/petlibro-local](https://github.com/smcneece/petlibro-local) project's published notes
(`docs/mqtt-protocol.md`, `docs/networking.md`, `docs/devices.md` at the pinned commit in
[THIRD_PARTY.md](../../THIRD_PARTY.md)), which in turn cite captures of the real Petlibro cloud and other
projects' work. It is rewritten here in our own words. LocalPaw has not yet seen a Petlibro device, so every
row is graded the way `events/codes.py` grades PetKit codes, and none is a claim that a model works.

| Grade | Meaning here |
|---|---|
| `reported` | The reference project states it from a capture or a device it ran. Not yet seen by us. |
| `inferred` | The reference project says it read it from data and did not prove it. |
| `confirmed` | Seen by LocalPaw on a device (none yet). |

Do not turn this file into code without a fixture for each message, taken from a capture or written from
a row here and marked as synthetic.

## Connection

- **The Dockstream 2 Cordless (WF04) opens with MQTT 3.1** (`MQIsdp`, level 3), seen by us on 2026-12-07 on
  real hardware (`confirmed`); a 3.1.1-only broker refuses it, so LocalPaw's port upgrades that hello (see
  `frontdoor.py`).
- Plain MQTT 3.1.1 on TCP **1883**, no TLS, with a username and password (`reported`). That is unlike PetKit,
  whose devices use TLS on 443 with a per-device signature.
- The client id is the device's serial number (`reported`); the serial prefix tells the model.
- Devices dial `mqtt.us.petlibro.com` (`reported`). The reference makes them reach a local broker by a DNS
  override of that name, and by a source-based port redirect for firmware that never asks DNS.
- Two fountains of the same model share one username and password (`reported`, one owner). The login is
  weak: treat it as a label, not a secret, and keep these devices on a trusted network.

## Topics

All under `dl/<model>/<serial>/device/<channel>/<direction>`, where `<model>` is the MQTT model code (not the
one printed on the box). `post` is the device speaking, `sub` is the server speaking.

| Channel | Device sends (`post`) | Server sends (`sub`) |
|---|---|---|
| `heart` | `HEARTBEAT` | nothing |
| `event` | events and state pushes | the reply to an event |
| `service` | the reply to a command | commands |
| `ntp` | `NTP` time request | the time answer (`NTP`, `NTP_SYNC`) |
| `config`, `system`, `ota` | seen on some models | not used |

| Device | Serial prefix | MQTT model |
|---|---|---|
| Dockstream 2 fountain | WF01, WF03 | PLWF106 |
| Dockstream 2 Cordless | WF04 | PLWF116 |
| Dockstream RFID fountain | WF02 | PLWF305 |
| One RFID feeder | AF06 | PLAF301 |
| Granary feeder | AF01 | PLAF103 |
| Polar wet-food feeder | AF05 | PLAF109 |
| Granary camera feeder (no video) | AF03 | PLAF203 |
| Air feeder (beta) | AF04 | PLAF108 |

A message is a JSON object with `cmd` (its type), `ts` (sender's clock, ms), `msgId` (a request and its
reply carry the same one) and `code` (0 means accepted). Everything the cloud sends also carries a `linkId`.

## What the server side must do (`reported`)

A device expects the cloud's part to be played, or it misbehaves:

1. **Answer `NTP`** on `ntp/sub` with the time, the timezone in whole hours and in seconds, and the next two
   daylight-saving transitions.
2. **Acknowledge the events that expect it**: `DEVICE_START_EVENT` (sent on every connect), and for feeders
   `GRAIN_OUTPUT_EVENT` and `WET_GRAIN_OUTPUT_EVENT` (repeating the `execStep`).
3. **Never echo a message that carries a `linkId`.** On the Polar, echoing a command reply made the device run
   the command again, forever.
4. **Ask for state** with `ATTR_GET_SERVICE` after a device connects and every few minutes.

## Fountains: Dockstream 2 (PLWF106) first (`reported`)

Commands go on `service/sub` as `ATTR_SET_SERVICE` carrying the attributes to change.

| Attribute | Meaning |
|---|---|
| `waterStopSwitch` | Pump. **0 is on, 1 is off** (inverted). |
| `lightSwitch` | Ring light, 1 or 0. |
| `lightAgingType` (1 static, 2 scheduled), `lightingStartTime`/`lightingEndTime` and their `...Utc` twins, `lightingTimes` | Light schedule. To end a schedule the times must be resent with type 1; the flag alone does nothing. |
| `useWaterType`, `useWaterDuration`, `useWaterInterval` | Type 1 is the intermittent mode, in minutes. |
| `filterLedSwitch`, `filterNextReplacementTimestamp` (ms) | Filter reminder light and due date. |
| `WEIGHT_CLR_SERVICE` with `threshold` | Zero the scale; replies use codes 3001, 3003, 3007 (one example each). |

State the device reports: `currentWeight` (grams of water), `waterStopSwitch`, `lightSwitch`,
`filterNextReplacementTimestamp`, and `electricQuantity` on the cordless model. The RFID fountain adds
`WEIGHT_CHANGE_EVENT` (which pet's tag was present, and the drop); newer RFID firmware and the cordless model
send `WATER_CAP_EVENT` sample bursts instead. Times in plans and windows are UTC, with local twins.

## Feeders: One RFID (PLAF301) next (`reported`)

`MANUAL_FEEDING_SERVICE` (`grainNum`), `FEEDING_PLAN_SERVICE` (replaces the whole list; times are **UTC**, and
`repeatDay` holds the weekdays of that UTC time, so a plan whose local and UTC dates differ moves by one day),
`SWITCH_DOOR_SERVICE`, settings by `ATTR_SET_SERVICE`, and `DISPLAY_MATRIX_SERVICE` for the LED matrix.
Events: `GRAIN_OUTPUT_EVENT` (`finished` with a positive `actualGrainNum` is a completed dispense; `type` 1
scheduled, 2 feed now, 3 the button), `WAREHOUSE_DOOR_EVENT`, `PET_IDENTIFY_EVENT` (a tag near or leaving),
`ERROR_EVENT`, `ATTR_PUSH_EVENT`. A feeder keeps its schedule but loses its clock on reboot.

## Behaviour that shapes our design (`reported`)

- **Restarting the broker reboots the devices**, and a feeder can come back with a clock minutes behind, or
  behind a meal it already fed, and feed again. So LocalPaw must never restart a broker a Petlibro device is
  connected to, and adding or removing a device must not restart one.
- Firmware appears to cache the cloud's IP and fall back to it if the local broker is briefly unavailable;
  blocking the device's internet access is the reliable way to keep it local. One firmware lists a second DNS
  server (8.8.4.4); one feeder revision never does a DNS lookup at all, so only a source-based redirect works.
- The Polar rejects a plate position outside 1 to 3 by running its motor continuously, so such a value must
  be impossible to send. Dispensing, lid and plate commands are never retried blindly.
- Plans can expire without cloud renewal on the Polar, so no unattended feeding is claimed for it.

## What to verify on real hardware first

Dockstream 2 only (the owner has one): connect and authenticate, `DEVICE_START_EVENT` and `NTP` answered,
`ATTR_GET_SERVICE` reply, `currentWeight` and filter fields, pump and light writes with their echo in
`ATTR_PUSH_EVENT`, reconnect after a LocalPaw restart without the device rebooting.

## Seen on a real device (2026-12-07, Dockstream 2 Cordless, firmware 0.3.61, hardware 1.0.0)

Graded `confirmed` here, because LocalPaw saw it.

- **Connect:** MQTT 3.1 (`MQIsdp`), through a source-based router redirect of port 1883; the device reconnects by itself after the broker restarts, and keeps its learned login.
- **`DEVICE_START_EVENT`** carries `channelPlanNum` and `success`; **heartbeat** carries `count`, `rssi` and `wifiType`.
- **`ATTR_PUSH_EVENT`** and the reply to **`ATTR_GET_SERVICE`** (which arrives on the **event** channel, attributes at the top level, with `code`): `electricQuantity` (battery %), `lightSwitch` (a boolean), `enableLight`, `lightAgingType`, `filterLedSwitch`, `filterNextReplacementTimestamp`, `powerType` (3 on mains), `radarGain`, `radarSensingThreshold`, `sensingWaterDuration`, `useWaterType`, `waterStopSwitch` (0, which is the pump on), and **`lowWater` = 750, a level in grams** (a full reservoir read 2746 g).
- **Water** comes from `WATER_CAP_EVENT` samples (`weight` in grams, `weightPercent`, `radarDetected`); this model sent no `currentWeight`.
