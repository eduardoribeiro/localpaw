# Device compatibility catalogue

The structured record behind the README's "Supported devices" section: per model, how it connects,
how far it has been verified, and what is known to be wrong. It records evidence; it is not a
promise. A model is only as supported as its **hardware status** says, and "protocol-verified" means a
firmware image was read, not that anyone ran the device.

Status: **foundation** (2026-12-04). Only PetKit exists today; other manufacturers get their own rows
when their adapters do (Phase 4+). `tests/test_device_compatibility.py` keeps this file in step with
the code and the README.

## Vocabulary

**Hardware status** (the README's three tiers, one-to-one):

| Value | Meaning |
|---|---|
| `confirmed` | Somebody ran the model against this project and reported what happened. |
| `protocol-verified` | Same firmware family, and the protocol was checked against that firmware, but nobody has run one. |
| `supported-untested` | Entity definitions exist and should be close; many come from a client of PetKit's cloud API, whose field names are not always the device's. |

**Link:** `Wi-Fi` (HTTP and/or MQTT to this add-on) or `BLE via parent` (no network of its own; a
mains-powered litter box or feeder relays for it).

**Locality** (proposed in the LocalPaw brief): L0 cloud required in normal operation, L1 hybrid, L2
local runtime with cloud-assisted provisioning, L3 fully local provisioning and operation, L4 open
hardware or firmware. **No model is classified yet.** Doing so needs two things nobody has recorded
per model: how it was provisioned, and a power-cycle reconnect with WAN blocked (acceptance test
A04). Until then every row says `unclassified`, and nothing here claims more than that.

**Firmware seen** lists firmware versions that appear in this project's evidence, with whose it was:
*owner* (the maintainer's own device) or *upstream* (reported in an issue or PR on
alex-so-3/petkit-local). It is not a list of tested versions.

## Litter boxes

| Product | Codename | Link | Hardware status | Firmware seen | Locality | Known issues and notes |
|---|---|---|---|---|---|---|
| Pura X | T3 | Wi-Fi | supported-untested | 1.491 (upstream) | unclassified | HTTPS API on 443, flat MQTT credentials and derived broker DNS reported (upstream #35) |
| Pura Max | T4 | Wi-Fi | confirmed | 1.652 (owner) | unclassified | Works only while keeping the device's real productKey (upstream #44); MQTT session and signup-loop reports (upstream #33, #34); event 19 is inferred as "deodorizing started" and deodorizing `result 6` is the normal outcome; `litter.percent` read 0 with an almost-empty box (plausible), while `usedTimes` stayed 0 across 55 visits (unexplained); K3 telemetry still under investigation |
| Purobot Max Pro 2 | T5 | Wi-Fi | confirmed | — | unclassified | Zero litter and visit counters reported (upstream #58) |
| Purobot Ultra | T6 | Wi-Fi | confirmed | — | unclassified | The firmware may take longer to fall back to MQTT 3.1.1 (upstream PR #41, not ported) |
| Purobot Crystal Duo | T7 | Wi-Fi | protocol-verified | — | unclassified | — |

## Feeders

| Product | Codename | Link | Hardware status | Firmware seen | Locality | Known issues and notes |
|---|---|---|---|---|---|---|
| Fresh Element Gemini | D4S | Wi-Fi | confirmed | 1.198 (owner) | unclassified | `result 4` seen twice with hopper 1 empty (`food1=0`); no hopper-2-empty case yet; one `err_code 8` on a dual hopper; HTTP only (never on the broker, per the owner), re-runs `dev_serverinfo`/`dev_signup` about every 163 s with `err=-2319` on every heartbeat; keep the device-facing MQTT TLS listener enabled |
| YumShare Dual-Hopper | D4SH | Wi-Fi | confirmed | 813, 876, 916 (upstream) | unclassified | fw 916 patcher and heartbeat reports (upstream #62); custom sound upload (#61); BusyBox `httpd` hang in patchers (#56) |
| YumShare Dual-Hopper 2 | D4SH | Wi-Fi | supported-untested | — | unclassified | Same codename as the Dual-Hopper |
| YumShare Solo / Solo 2 | D4H | Wi-Fi | supported-untested | 813, 867 (upstream) | unclassified | Scheduled meals use a single `a` amount (ported in 2.8.0, hardware-tested upstream on a D4H2); `main.flv` crashes the camera server on fw 813 (upstream #38) |
| Fresh Element Solo | D4 | Wi-Fi | confirmed | 1.255 (owner) | unclassified | Runs fully local; PetKit's cloud answers `704` because it was never added to an account. Feeds delivered (`real_amount` 10); `result 4` seen with `food: 0`. A scheduled midnight meal did not run. 3.44.1 serves the schedule in the format captured from the real cloud on firmware 1.267 (one `a` in tenths of a portion, `latest` capped at five, a full signup `settings` block with `factor` 10; upstream PR #68), unverified on 1.255. HTTP only (never on the broker, per the owner); re-runs `dev_serverinfo`/`dev_signup` about every 147 s. Provisioning discovery failure fixed in this fork (upstream #3) |
| Feeder D3 | D3 | Wi-Fi | supported-untested | — | unclassified | — |
| Feeder / Feeder Mini | feeder, feedermini | Wi-Fi (no Bluetooth radio) | supported-untested | — | unclassified | Cannot be provisioned from the Provision tab; its signup carries no id or serial |

## Fountains

| Product | Codename | Link | Hardware status | Firmware seen | Locality | Known issues and notes |
|---|---|---|---|---|---|---|
| EverSweet Ultra AI | W7H | Wi-Fi | confirmed | 456 (upstream) | unclassified | Water Change removed because `start_action: 5` crashes the device; Deep Clean needs boiling water |
| EverSweet Max Cordless | CTW3 | BLE via parent | confirmed | — | unclassified | Relay writes wait for the link (2.8.0); a parent in range is required; an HTTP-only ESP32 parent (a D4) relayed one over HTTP and its readings are read as of 2.12.0; behind an ESP32 parent it is **readings only** (controls unavailable) until direct Bluetooth lands (ADR-0012) |
| EverSweet 3 Pro | W5 | BLE via parent | protocol-verified | — | unclassified | Field-verified upstream behind a D4SH relay; cross-checked against slespersen/PetkitW5BLEMQTT; whether a settings write wants 13 or 14 bytes is unresolved |
| EverSweet | W4 | BLE via parent | protocol-verified | — | unclassified | Shares the W5 protocol |
| EverSweet Solo 2 | CTW2 | BLE via parent | protocol-verified | — | unclassified | Shares the W5 protocol |

## Air purifiers

| Product | Codename | Link | Hardware status | Firmware seen | Locality | Known issues and notes |
|---|---|---|---|---|---|---|
| Pura Air smart spray | K2, K3 | BLE via parent | supported-untested | — | unclassified | Entity definitions assume a Wi-Fi purifier that does not exist; a K3 is bound through its T4 and is not a relay entry |

## Architecture and Bluetooth relay matrix

What each model can do in LocalPaw depends mostly on its platform. The **Linux** models (Ingenic or
Axera) can hold an MQTT session with this add-on, so commands are instant and they can relay a
Bluetooth accessory both ways. The **ESP32** models talk plain HTTP. Commands still reach them
through the heartbeat queue, but a Bluetooth accessory behind one is read-only. The hardware status
of each model is in the tables above; this matrix does not raise it.

| Product | Codename | Platform | Commands from LocalPaw | Camera / on-device AI | Bluetooth relay for an accessory |
|---|---|---|---|---|---|
| Purobot Max Pro 2 | T5 | 🟢 Linux (Ingenic, MIPS) | ✅ Instant over MQTT once the **MQTT TLS Bypass** patcher is applied; otherwise queued for the HTTP heartbeat (~10 s) | ✅ / ✅ | ✅ Readings and control, while on MQTT |
| Purobot Ultra | T6 | 🟢 Linux (Ingenic, MIPS) | ✅ As T5 | ✅ / ✅ | ✅ As T5 |
| Purobot Crystal Duo | T7 | 🟢 Linux (Ingenic, MIPS) | ✅ As T5 (protocol-verified only) | ✅ / ✅ | ✅ As T5 (untested) |
| YumShare Dual-Hopper / 2 | D4SH | 🟢 Linux (Ingenic MIPS; localkit reports Axera on gen 2) | ✅ As T5 on MIPS units | ✅ / gen 2 only | ✅ As T5; W5 and CTW3 field-verified upstream behind a D4SH |
| YumShare Solo / Solo 2 | D4H | 🟢 Linux (Ingenic, MIPS) | ✅ As T5 | ✅ / Solo 2 only | ✅ As T5 (untested) |
| EverSweet Ultra AI | W7H | 🟢 Linux (ARM) | ⚠️ HTTP heartbeat queue: the MQTT TLS Bypass patcher is MIPS-only for now | ✅ / ✅ | ❓ Not offered as a relay here; localkit lists it as a Bluetooth proxy |
| Pura Max | T4 | 🟡 ESP32 | ⚠️ HTTP heartbeat queue (~10 s); stock firmware never reaches the MQTT broker | — | ⚠️ Readings only. A K3 is linked, not relayed, and its consumables arrive in the T4's HTTP telemetry |
| Pura X | T3 | 🟡 ESP32 (inferred) | ⚠️ As T4 | — | ⚠️ Readings only (inferred) |
| Fresh Element Gemini | D4S | 🟡 ESP32 | ⚠️ As T4 | — | ⚠️ Readings only (inferred) |
| Fresh Element Solo | D4 | 🟡 ESP32 | ⚠️ As T4 | — | ⚠️ Readings only, **confirmed** with a CTW3 (2026-12-05) |
| Feeder D3 | D3 | 🟡 ESP32 (inferred) | ⚠️ As T4 | — | ⚠️ Readings only (inferred) |
| Feeder / Feeder Mini ¹ | feeder, feedermini | 🟡 ESP32 | ⚠️ As T4 | — | ❌ No Bluetooth radio |
| EverSweet Max Cordless | CTW3 | 🔵 Bluetooth only | Through its relay | — | Needs a parent |
| EverSweet Solo 2 | CTW2 | 🔵 Bluetooth only | Through its relay | — | Needs a parent |
| EverSweet 3 Pro | W5 | 🔵 Bluetooth only | Through its relay | — | Needs a parent |
| EverSweet | W4 | 🔵 Bluetooth only | Through its relay | — | Needs a parent |
| Pura Air smart spray | K2, K3 | 🔵 Bluetooth only | K3: settings through its litter box (`k3Config`) | — | Linked to a litter box, never relayed (see AGENTS.md) |

Notes:

- **Every Linux model needs a patch before it reaches the broker.** These models compile PetKit's CA
  into `ctrl` and refuse any other broker until the **MQTT TLS Bypass** patcher (panel, Patchers tab)
  is applied. Without it they stay on HTTP: commands still arrive through the heartbeat queue, but a
  Bluetooth accessory behind them is readings-only too. The camera needs the **Local Camera
  Streaming** patcher. localkit also modifies these models (over telnet or serial), so "native" does
  not mean "unmodified".
- **An ESP32 relay gives readings, not control.** Stock ESP32 firmware only trusts PetKit's CA, and
  LocalPaw does not ship modified firmware (localkit's OTA image is what makes its ESP32 models a
  "Bluetooth Proxy"). Such a parent still forwards a fountain's readings over HTTP (event 53), so
  battery, filter, water and pump sensors work. The controls are unavailable in Home Assistant and
  absent from the panel (`devices/ble/relay_policy.py`).
- **If every device you own is ESP32**, a Bluetooth fountain still reports through it but cannot be
  controlled. Direct Bluetooth control through a Home Assistant Bluetooth proxy (ESPHome) is coming
  ([ADR-0012](adr/0012-direct-ble-transport.md)). Until then a direct-Bluetooth integration such as
  [aavdberg/ha-petkit](https://github.com/aavdberg/ha-petkit) can control it, at the cost of
  duplicated entities.
- ¹ **Feeder / Feeder Mini** have no Bluetooth radio, so they cannot be provisioned from the
  Provision tab: they need a DNS redirect of PetKit's API name to this add-on, on port 80.

## Capabilities

Capabilities are declared per device by the PetKit adapter and graded by evidence (all
`fixture-tested` today). They are listed live at `GET /api/v2/devices/{id}/capabilities`; the
families are:

| Family | Capabilities declared |
|---|---|
| Feeder | `food.dispense`, `food.dispense.cancel`, `feeding.schedule`, `feeding.completed` |
| Litter box | `litter.clean`, `litter.dump`, `litter.visit`, `litter.level`, `litter.weight` |
| Fountain | `filter.remaining`; W7H adds `water.flush`, `water.refill` |
| Timezone push | `device.timezone`, only on T5, D4H, D4SH and W7H |

## Adding or changing a row

Change a status only on evidence you can point to: a capture, a report from the device's owner, or a
firmware read. Say which firmware and which transport. Keep `unclassified` until the provisioning route
and a WAN-blocked reconnect are recorded. See [CONTRIBUTING.md](../CONTRIBUTING.md) for how to attach a
capture safely, and update the README's tier tables in the same change.
