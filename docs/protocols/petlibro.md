# Petlibro device protocol (working notes)

Status: **reported, and confirmed on one device** (a Dockstream 2 Cordless, 2026-12-07 and 2026-12-08, see the last
section). Everything else below comes from the MIT-licensed
[smcneece/petlibro-local](https://github.com/smcneece/petlibro-local) project's published notes
(`docs/mqtt-protocol.md`, `docs/networking.md`, `docs/devices.md` at the pinned commit in
[THIRD_PARTY.md](../../THIRD_PARTY.md)), which in turn cite captures of the real Petlibro cloud and other
projects' work. It is rewritten here in our own words. Every row is graded the way `events/codes.py` grades
PetKit codes, and none is a claim that a model other than the one checked works.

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
| `system` | `BINDING`, and the replies to the collar commands | the reply to `BINDING` |
| `config`, `ota` | seen on some models | not used |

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
| `useWaterType`, `useWaterDuration`, `useWaterInterval` | Type 0 is continuous flow (seen on a Dockstream 2 Cordless, 2026-12-07), type 1 the intermittent mode; the duration is the minutes it runs and the interval the minutes it rests (`reported`; which is which is `inferred`). LocalPaw sends type 1 together with both minutes, and never when the device has not reported them. Writes are unverified: none has been sent to a device. |
| `filterLedSwitch`, `filterNextReplacementTimestamp` (ms) | Filter reminder light and due date. |
| `WEIGHT_CLR_SERVICE` with `threshold` 550 (its own command, not `ATTR_SET_SERVICE`) | Zero the scale (LPW-227, early beta, `inferred`). The only example is Petlibro Local's note on a Dockstream 2: `threshold` 550, answers by `code` under one `msgId`: 0 accepted, 3001 working, 3003 done (its text carries the new baseline), 3007 refused while the water container was still on the scale. LocalPaw sends that message from a *Calibrate scale* button, one at a time, and reads the codes the same way (3001 is progress, never a refusal). Petlibro Local never sends it from a button itself: it only decodes the reply. Take the container off first. |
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

LocalPaw (3.15.0, LPW-104 first slice) acknowledges `GRAIN_OUTPUT_EVENT` and `WET_GRAIN_OUTPUT_EVENT` repeating `execStep`, and keeps `finished`, `actualGrainNum` and `type` as the last meal; no feeder attribute name is read, because none is confirmed. Nothing that moves food is sent yet. All of it is `reported` and unseen on a feeder.

**Feeding plan (3.16.0, LPW-104 second slice).** LocalPaw stores the owner's plan (local times, local weekdays, portions: 1 to 5 on the One RFID, 1 to 12 on the Granary) and shows the next meal. It is **not sent** (the item format is in "Feeding plan item format" below): the feeder keeps running the plan it has, so the API says `on_device: false` and the LPW-110 clock guard does not trust it. `plans.utc_form` is the conversion the sender will need: the device's plan is UTC and `repeatDay` is the weekday of the UTC time, so a local time on the far side of UTC midnight moves a day (local 20:00 Monday in UTC-5 is 01:00 Tuesday), and because the device holds a fixed UTC time, the same local meal shifts an hour at a daylight-saving change until the plan is sent again.

**Clock (`inferred`, LPW-110).** Every message carries `ts`, the sender's clock in milliseconds; LocalPaw reads it
from heartbeats as the device's offset (shown as a diagnostic, for every model). A feeder more than 30 s out is
sent the time answer unasked, unless a scheduled feed lies between its clock and the true time (a jump would skip
or repeat it), or the schedule is not known (it is not kept yet), and at most once in ten minutes. That a device
accepts an unasked time answer is not confirmed, and `ts` as the device's own clock is checked only by the
Clock offset a fountain now reports. Nothing is sent to a fountain for this.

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

### Writes and the connection, seen on the same device (2026-12-08, LocalPaw 3.11.2)

- **Pump and light work with a single field** (`confirmed`): `ATTR_SET_SERVICE` with only `waterStopSwitch`
  (0 runs the pump) or only `lightSwitch` (1 or 0), on `service/sub`, with a `msgId` of our own (`lp1`, `lp2`, ...).
  No `linkId` and no whole group of settings are needed on this model. Four commands (light off and on, pump off
  and on) each went the full way.
- **The reply** is `ATTR_SET_SERVICE` on `service/post` with the same `msgId` and `code` 0, about 0.1 to 0.25 s
  after the command, and then an `ATTR_PUSH_EVENT` on `event/post` (about 0.1 s later) that carries the new value.
  The state request is answered differently: `ATTR_GET_SERVICE` is replied to on the **event** channel.
- **A push after a write can carry other fields**: one carried `MaxContinuousDuration` 300, `coolingEnable` 1 and
  `coolingIntervalTime` 60 (the pump's duty cycle, meaning not confirmed) without the switch itself.
- **The device connects with a persistent session** (clean-session flag off), **twice, about 20 s apart**, with the
  same client id, and does **not** subscribe again on the second connection. A broker that does not carry the
  subscriptions across that takeover delivers the device nothing: commands were published and never arrived (3.11.0,
  3.11.1). LocalPaw's broker therefore gives every device connection a clean session and subscribes the device to
  `dl/<model>/<serial>/device/+/sub` itself (3.11.2).
- **`lowWater`** is a level in grams (750 here), not a flag; the card derives "low water" from the scale and it.


## What proxy mode observes (LPW-13, observe slice)

Not yet seen on a real cloud. When the owner turns observe on, LocalPaw keeps the cloud's side of each exchange in
a bounded list (200 entries, in memory) of `{channel, cmd, allowed, rules, redacted body}` and writes only the blocked
rules (`rule`, `channel`, `cmd`, counts) to `petlibro_proxy_blocked.json`. Those two are where the open questions in
ADR-0013 get answered: which cloud-originated messages exist beyond `DEVICE_CONFIG_SYNC`, `FEEDING_PLAN_SERVICE` and the
commands, and whether the real broker accepts the device's credentials from another address. Anything learned goes
here, graded `reported` until a capture says more.

**Relay (3.20.0).** Delivered to a fountain only: `ATTR_SET_SERVICE` carrying nothing but `waterStopSwitch`,
`lightSwitch`, `useWaterType`, `useWaterDuration` or `useWaterInterval` (each checked: the switches 0 or 1, the minutes
1 to 1440), and `ATTR_GET_SERVICE`, on the `service` channel. The device gets a message rebuilt from those keys plus
`cmd`, `ts`, `msgId`, `linkId` and `code`. A feeder never receives a cloud message. The allowlist is built from what
LocalPaw's own controls already write, so it is `reported`: whether the real cloud's app commands look like this is
what observe mode will show.

## Shared history (LPW-16, 3.21.0)

Readings only, from the attribute report a device just sent: `currentWeight` becomes `water.level` (grams, `reported`) and
`electricQuantity` becomes `device.battery` (percent, `reported`). The pump and light switches are states, not samples, and
`filterNextReplacementTimestamp` is a date; none is recorded. Events (`GRAIN_OUTPUT_EVENT`, drinking sessions) are not
projected until their meaning is confirmed on a device. A device's history id is a local integer issued once per serial
(from 2,000,000,000) and kept across forgetting.

## Feeding plan item format (`reported`, LPW-141)

Read on 2026-12-11 from the published source of [smcneece/petlibro-local](https://github.com/smcneece/petlibro-local) (MIT;
facts only, no code taken), which sends it to a **One RFID, firmware 3.0.72**. LocalPaw has not seen it on any feeder.

`FEEDING_PLAN_SERVICE` on the `service` channel replaces the **whole** list:

```json
{"cmd": "FEEDING_PLAN_SERVICE", "ts": 1700000000000, "msgId": "<id>",
 "plans": [{"planId": 5123456, "executionTime": "13:00", "repeatDay": [1, 3],
            "enableAudio": false, "audioTimes": 1, "grainNum": 3, "syncTime": 1700000000000}]}
```

| Field | Meaning | Grade |
|---|---|---|
| `executionTime` | `HH:MM`, **UTC** (a plan sent as `17:54` fired at 19:54 CEST) | reported, confirmed on one device by the source |
| `repeatDay` | UTC weekdays, **1 Monday to 7 Sunday** (LocalPaw's own are 0 to 6) | reported |
| `grainNum` | portions | reported |
| `planId` | an integer; the source uses random ids from 5,000,000 and keeps one per meal across edits | reported; whether a feeder needs it is **unknown** |
| `enableAudio`, `audioTimes` | the feed sound and how many times | reported |
| `syncTime` | milliseconds when the plan was written; the feeder echoes it back | reported |
| `skipEndTime` | milliseconds; the feeder skips an occurrence before it (used at daylight-saving changes so a meal is not served twice) | reported, not used by LocalPaw |

- **Acknowledgement.** The feeder answers `FEEDING_PLAN_SERVICE` with `code` 0 and the `plans` it now holds, with every
  `planId` and `syncTime`; the source treats that echo as the proof the plan was taken (seen on a One RFID only).
- **The feeder asks too.** `GET_FEEDING_PLAN_EVENT` from the device is answered, on the `sub` topic, with
  `GET_FEEDING_PLAN_EVENT`, `code` 0 and the plan list. An empty list is accepted: the feeder reports code 2099 and keeps
  running the schedule it has.
- **Daylight saving.** The device holds a fixed UTC time, so the plan must be re-sent when the zone's offset changes;
  the source shifts times and, on a fall back, sets `skipEndTime` once so a meal inside the repeated hour is not
  served twice. LocalPaw does not send plans yet.
- **Polar** uses a different command (`WET_GRAIN_FEEDING_PLAN_SERVICE`, one plan per feed) and is not covered here. Its
  controls (LPW-109) are documented in `manufacturers/petlibro/polar.py`: serve a plate (the manual plan, id 666666666,
  with a duration that is 1 until the owner has picked the unit), stop, open or close the lid, move the plate. Ported
  from Petlibro Local, `reported` and not run on a Polar by either project's maintainer.

Built in LocalPaw but **not sent**: `plans.wire_items` (the stored plan to these items, with UTC times and 1 to 7
weekdays, one meal becoming two items in a week that crosses a clock change) and `feeder.plan_message` (the envelope;
an empty list is refused unless asked for, since it would erase the feeder's schedule). Nothing calls them.
The sender, its receipt, the panel confirmation and the daylight-saving re-send remain in LPW-104, hardware-gated,
and never send to a real feeder without the owner's go-ahead. Still unknown: whether the id is needed, what a feeder
answers to a malformed item, and the Granary's behaviour (the source documents the One RFID and the Polar).

## Names from two other projects (`reported`, LPW-156)

Read on 2026-12-28; **facts only, no code taken**, and nothing was tested against Petlibro's cloud (LocalPaw never contacts it).
Both are public references, and neither speaks the local MQTT protocol this document describes:

- [jjjonesjr33/petlibro](https://github.com/jjjonesjr33/petlibro) (GPL-3.0, commit `132e68d`) is a Home Assistant integration
  over Petlibro's **cloud** HTTP API; `docs/api-documentation.md` lists the fields it reads. The cloud and the device
  messages share many names (`surplusGrain`, `barnDoorState`, `powerType`, `electricQuantity`, `lightSwitch`,
  `screenDisplaySwitch`, `disableHardwareButton` are the same on both), but not all, so every name below is a **candidate**
  to look for in a feeder's own reports, not something to send.
- [Dr-Crow/plaf203](https://github.com/Dr-Crow/plaf203) (MIT, commit `f3a1633`) is a firmware dump and boot-sequence
  exploration of the PLAF203 camera feeder. It has **no protocol knowledge we can use**: it documents a root-access method and
  a serial command for the motor, neither of which LocalPaw will use. One fact is worth keeping: that feeder runs
  **Tuya's IPC stack** (`start_tuya_ipc.sh`, a Tuya config), which matters for the Tuya work, not for this one.

### Fields the first project reads that LocalPaw does not yet know

| Field (cloud) | Meaning there | What it could give us | Local equivalent |
|---|---|---|---|
| `barnDoorError` | door obstruction (bool) | the door-jam reading without waiting for `ERROR_EVENT` 2032 | not seen locally; look in a feeder's attribute report |
| `exceptionMessage` | text such as `Rotor stuck`, `Calibration error` | a named feeder fault | not seen locally; `ERROR_EVENT` carries only a code |
| `runningState` | `IDLE` or `RUNNING` | whether the feeder is dispensing | we use `GRAIN_OUTPUT_EVENT` steps |
| `batteryState` | `low`, `normal` | a low-battery flag from the feeder itself | not seen locally; ours is `electricQuantity` at 20% or under |
| `powerState` | `USING`, `CHARGING`, `CHARGED` | charge state | not seen locally; `powerType` only |
| `unitType` | the app's unit: 1 cup, 2 oz, 3 g, 4 mL | the owner's food or water unit | ours is chosen in LocalPaw (ADR-0017) |
| `childLockSwitch` | child lock | a lock on the Luma litter box and others | not seen locally |
| `enableLowBatteryNotice`, `enablePowerChangeNotice`, `enableReGrainNotice` | the app's alert switches | nothing: they steer the app's push notices, not the device | not applicable |
| `todayFeedingTimes`, `todayFeedingQuantity`, `todayEatingTimes` | day totals | none: LocalPaw counts from its own history | not applicable |
| `useWaterType` 0 constant, 1 intermittent, 2 **sensed**; `useWaterInterval`, `useWaterDuration`, `sensingWaterDuration` | the fountain's flow mode | a third mode, **sensed**, which our Flow mode select does not offer | `waterStopSwitch`, already read |

### Models the first project lists that LocalPaw does not support

| Model | Notes there | State here |
|---|---|---|
| **Granary 2 Vision (PLAF205)** | camera feeder with a free-feeding ("Smart Feed") mode (`feedingMode` `FREE` or `PLAN`), `bowlMode` single or dual, left and right bowl weights in grams, `portionToGramRatio`, `autoFeedMaxWeight`, radar and human detection | not supported; no serial prefix known |
| **Space Smart Feeder** | its own feeder class | not supported; no serial prefix or product code known |
| **Luma Smart Litter Box (PLLB001)** | the product code is on its class; no serial prefix is known, so the owner picks it when enrolling | **status only, early beta** (LPW-219): activity, cat inside, waste bin, litter low, faults, filter, visits and cleanings. Nothing that moves it is ever sent (`luma.allowed_outgoing`). See "Luma" below |
| Dockstream 2 Smart Fountain, Dockstream (2.5 L), RFID fountain, Cordless | | supported (PLWF106, PLWF105, PLWF305, PLWF116) |

Nothing here is a device command: the cloud's settings calls (`updateFeedingMode`, `waterModeSetting`, `manualFeedNow`)
do not map onto local messages, and no local message name for them is known.

## Luma Smart Litter Box (PLLB001), status only (LPW-219)

Early beta, from Petlibro Local's `luma.py` and mkshb's captures (firmware 1.0.21). Run once on a real Luma without the cloud: status,
a 19 s visit with a test cat and a cleaning showed up. A real cat, a full bin and a fault have not been seen. Every reading is graded `reported`.

- **Transport.** TLS on 8883 by default; it falls back to plain MQTT 3.1.1 on 1883 about 0.24 s after 8883 is rejected. The router
  needs, for this device only, a DNAT of TCP 1883 to LocalPaw and a REJECT of TCP 8883 (plus masquerade on the same subnet). It asks
  8.8.8.8 directly, so a DNS override does nothing. **Rejecting 8883 without the 1883 redirect sends its login and short-lived storage keys
  unencrypted over the internet.**
- **Topics.** `dl/PLLB001/<SN>/device/{event,service,heart,ntp,config}/{post,sub}`; client id is the serial.
- **Needed from us.** The NTP answer and the ack of `DEVICE_START_EVENT`; `SERVER_CONFIG_GET` may go unanswered. LocalPaw also asks for its state
  with `ATTR_GET_SERVICE`.
- **Never sent.** No cleaning, leveling, emptying or setting. A cat can be inside it and one owner saw a cleaning that did not stop when
  obstructed. `luma.allowed_outgoing` is the only list, enforced where a message leaves (`service.guarded`).
- **Kept fields.** Only `luma.KEEP`. It also sends temporary cloud-storage keys, its Wi-Fi name and camera ids; none reaches a reading, the panel or a log.
- **Visits and cleanings** are filed in the shared history as `litter_visit` / `litter_clean`, receipt-timed and graded `reported`. They are
  not counted as PetKit visits (the projections accept only confirmed numeric HTTP reports); `visits_today` is the Luma's own tally.

## Pairing a collar to a One RFID (PLAF301), early beta (LPW-223)

From Petlibro Local's collar pairing (v2026.12.4, maslygan's PR #40), run by its author on a One RFID (firmware 3.0.72, local
broker, no cloud). The commands were captured from the Petlibro app's own pairing. `reported`; the owner of this repo has no One RFID.

| Step | Message to `service/sub` | Answer |
|------|--------------------------|--------|
| Wait for a collar | `DISCOVERY_RFID_SERVICE` | on `service/post`, `code` 0 and `rfids: [<tag>]`, only once a collar is held to the front of the feeder (4 s after the request in the capture, 12 s in a live run). |
| Pair it | `ADD_OR_UPDATE_RFID_SERVICE` with `rfids: [<tag>]`, its own `msgId` | on `system/post`, `code` 0. |
| End pairing mode | `DISCOVERY_STOP_SERVICE` with the **same `msgId` as the add** | none seen. |

- **One tag only.** A command with two tags left only the last one working, so a collar paired before (in the Petlibro app) stops opening
  the lid once another is paired here. The feeder never says which tag it holds, so nothing can be read back.
- A reply counts only for the request with the same `cmd` and `msgId`; `code` must be the integer 0; the read must be exactly one distinct
  tag of 6 to 20 digits. STOP is sent on every way out (tried twice), and a second pairing on the same feeder waits for it.
- A collar another pet already holds is refused before anything is paired; the tag is linked to the chosen pet (as a `petlibro` link) only
  after the feeder confirmed, and only if the pet still exists and no other pet took the tag meanwhile.
- `DEL_RFID_SERVICE` was seen in the capture only and is not sent: pairing a new tag already stops the old one working.

## The container on the fountain's scale

A Dockstream's scale weighs the container along with the water. `reported` (Petlibro Local, one owner each): container off
reads 0, container on and empty reads about 599 g on a 2.5 L Dockstream (PLWF105), 620 g on a Dockstream 2 (PLWF106) and
**711 g on the RFID fountain (PLWF305, issue #54)**. LocalPaw takes the model's figure off by default (600 for the first two,
711 for the RFID fountain, nothing for a model nobody has measured), and the owner's Empty container weight setting wins. The
RFID fountain reports no low-water level of its own, so its default is 500 g of water left.

## BINDING (registration)

`reported`, not seen on a device here: from Petlibro Local v2026.12.7 (PR #55, adbsmith's capture of an RFID fountain,
firmware 1.0.21), and from rgnv for camera feeders. A device registers itself on `system/post` the first time it
connects after its Wi-Fi was set up:

```json
{"cmd":"BINDING","msgId":"..","memberId":1,"type":2,"pid":"PLWF305","mac":"..","hardwareVersion":"1.0.0","softwareVersion":"1.0.21","ts":..}
```

`memberId` is the owner's Petlibro account number (or whatever number the device was set up with): it is not kept and
not logged. LocalPaw answers on `system/sub` with `{"cmd":"BINDING","msgId":"<same>","code":0}`. Without an answer the
fountain hung up after 20 seconds and went back to setup mode, and camera-feeder firmware 3.1.49 and later is reported to
wait for it before it sends `DEVICE_START_EVENT`. A message that already carries a `code` is an answer and is not answered;
a Luma is status only and is told nothing.

## Putting a device on Wi-Fi without the app (LPW-240), early beta

`addon/tools/petlibro_wifi_setup.py` is adapted from Petlibro Local's `tools/wifi_setup.py` (adbsmith). A device in setup mode
opens an unencrypted, password-less hotspot (`PL-...`) and reads one UDP packet on port **17484** at `192.168.1.1`:
`"DL"`, `03 00 00 <length>`, four length-prefixed UTF-8 strings (Wi-Fi name, password, `<broker>:1883`, account `"1"`), `FF`.
It sends no reply; closing its hotspot is the sign it took the message. The tool refuses to send unless 17484 is open and 17483
refuses, so a home router at the same address never receives the Wi-Fi password. `reported`: run by its author on one RFID
fountain (PLWF305, firmware 1.0.21) and never here; the port is always 1883, so redirect it to `petlibro_port` as for any device.
