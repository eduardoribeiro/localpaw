# Petlibro: rollback and regression report

Ticket LPW-160 (P4.6 of [the master specification](LOCALPAW_MASTER_SPEC.md)). Written 2026-12-11 against 3.22.0.
Petlibro support is **experimental**: confirmed on one Dockstream 2 Cordless, fixture-tested for everything else.

## Rollback

Petlibro is off by default and independent of the PetKit side: it has its own broker port, its own files and its own
Home Assistant topics. Going back is a sequence of independent steps; do only the ones that apply.

### 1. Put a device back on Petlibro's cloud (the step that matters)

A redirected device talks to LocalPaw instead of Petlibro. To return it:

1. **Remove the redirect** you added: the router's DNAT rule for the device's port-1883 traffic, and/or the DNS
   override of `mqtt.us.petlibro.com` (or whatever name you redirected). Without this the device keeps dialling
   LocalPaw whether LocalPaw is running or not.
2. **Power-cycle the device** (a fountain or feeder reconnects at boot; it does not pick up a changed route while
   it holds a session). It then talks to Petlibro's cloud again with its own credentials, which LocalPaw never
   changed. Check it in the Petlibro app.
3. A **feeder keeps running the schedule it holds** while it is offline, but loses its clock on a reboot (LPW-110):
   check its time in the Petlibro app, and give it a manual feed from its button if a meal matters. LocalPaw sets a
   feeder's clock only once the feeder has acknowledged a plan sent from here (`POST /api/petlibro/plan/send`), so it
   knows which meals a jump would skip or repeat.

Nothing was written to the device's flash by LocalPaw except what you sent through it (a pump or light switch, a
flow mode, a clock correction). Settings you changed that way stay as they are; change them back in the Petlibro app.

### 2. Stop LocalPaw's Petlibro side

- **Proxy mode off first**, if it was on: Settings, Cloud proxy, mode **Off** (the setting is panel-only, no option
  or flag). Off closes the upstream sessions at once. In `observe` or `relay` LocalPaw holds a connection to
  Petlibro's real broker signed in as the device; turning it off ends that connection.
- Then set the add-on option **`petlibro_enabled` to `false`** and restart the add-on. The Petlibro broker, its
  listener and the service stop; PetKit devices are untouched because the Petlibro runtime never shares a listener,
  a topic tree or a store with them.
- **Do not restart anything the Petlibro device is connected to while it is feeding** (AGENTS.md: never restart a
  broker near a meal). Pick a time away from a scheduled feed.

### 3. Clean up what LocalPaw left behind (optional)

| What | Where | To remove |
|---|---|---|
| Learned device credentials, enrolled serials | `{data}/petlibro.json` | delete the file, or **Forget this device** in the drawer |
| Stored feeding plans | `{data}/petlibro_plans.json` | delete the file |
| Local history ids | `{data}/petlibro_history_ids.json` | keep it if you may come back: it is what keeps a device's history under the same id |
| Proxy settings, blocked rules | `{data}/petlibro_proxy.json`, `petlibro_proxy_blocked.json` | delete the files |
| History rows (`manufacturer = 'petlibro'`) | `{data}/petkit.db` | pruned by the shared-history retention cap; no separate delete is offered |
| Home Assistant entities | the MQTT integration | **Forget this device** (3.22.1 and later) removes them; before that, delete the device in Home Assistant by hand (see below) |

Stop LocalPaw before deleting its files. A restore from an add-on backup brings the files back as they were.

**Home Assistant entities (fixed in 3.22.1, LPW-161).** **Forget this device** now removes the device's entities
and clears its retained discovery, state and availability topics. If Home Assistant's broker was not connected at
that moment, nothing is removed (the log says so): delete the device in Home Assistant (Settings, Devices, the
Petlibro device, Delete), or clear the retained topics `homeassistant/+/petlibro_<serial>_*/config` and
`localpaw/petlibro/<serial>/#` with an MQTT client. **Turning Petlibro off** (`petlibro_enabled` false) does not remove the entities: they are published `offline` at
start, so they show as unavailable. **Forget each device before switching Petlibro off** if you want them gone. Versions before 3.22.1 never removed them.

### 4. Roll back a LocalPaw version

Add-on backups and the version pin work as for any release; no Petlibro file has a format that a downgrade cannot
read (the files are JSON; unknown keys are ignored, a damaged file loads as empty and says so in the log). Downgrading
below 3.9.0 removes Petlibro entirely; the files are then ignored. The shared-history table rows keep their
`manufacturer` column and are not read by an older version.

## Regression report

Run on 3.22.0 (`pytest`: 2469 passed, 1 skipped; `ruff check`: clean). "Proven" means a test in this repository
shows it; **no row is proven on hardware except where it says so**, and the hardware column is the owner's one
Dockstream 2 Cordless (2026-12-07/08). The matrix is `LOCALPAW_MASTER_SPEC.md` section 13.

| ID | Scenario | Status | Evidence |
|---|---|---|---|
| A01 | PetKit regression | **Proven by tests** | the whole PetKit suite is unchanged and passes; the Petlibro code adds no import into PetKit modules and a PetKit topic never reaches it (`test_the_publisher_takes_petlibro_command_topics_out_of_the_petkit_stream`) |
| A02 | Mixed devices, no topic leakage | **Partly** | topic isolation per client and the router split are tested (`test_petlibro_policy`, `test_petlibro_runtime`); **not run with a real PetKit and a real Petlibro device connected together** |
| A03 | Enrol a new Petlibro | **Proven by tests and on hardware** | bounded, per-serial window; unauthorized and unknown clients refused; credential never in a view (`test_petlibro_policy`, `test_petlibro_frontdoor`); enrolled on the Dockstream 2 Cordless. The HA broker is never restarted: LocalPaw runs its own listener |
| A04 | WAN blocked, reconnect after power cycle | **Partly, hardware** | the Dockstream reconnects and reports through LocalPaw with the redirect in place (hardware, 2026-12-08); with Petlibro's cloud unreachable *as well* was not separately tested |
| A05 | Feed command: exactly one dispense | **Fixture only** | Feed Now is sent once, acknowledged, confirmed by the dispense event; a second ask is refused while one is unanswered; out-of-range refused before sending (`test_petlibro_service`). **No feeder has been available**; hardware-gated (LPW-104) |
| A06 | Offline or expired command | **Proven by tests** | a command to a silent device is a rejected receipt and is never queued; actuators are never retained (`test_a_command_for_an_enrolled_but_silent_device_is_a_rejected_receipt_with_a_reason`, `test_feed_now_is_refused_for_a_silent_feeder_and_a_fountain_and_is_never_queued`) |
| A07 | Clock, DST, reboot | **Fixture only** | clock correction is held while a meal lies in the stretch it would skip or repeat, and the stretch carries a margin (`test_petlibro_service`); the DST-safe UTC conversion is tested for a week across a clock change. The plan sender does not exist yet, so a daylight-saving re-send is not built (LPW-104) |
| A08 | Home Assistant outage | **Partly** | the service answers devices with no HA publisher, and a reconnect replays discovery without duplicates (`test_an_update_from_a_device_reaches_home_assistant_and_a_reconnect_replays_it`); the automated `--no-ha` boot test covers PetKit, **not Petlibro** |
| A09 | Storage restart, backup restore | **Fixture only** | credentials, plans, history ids and proxy settings persist across a reload; a damaged file loads as empty; ids are never reissued. **No backup restore demonstrated on a Petlibro install** |
| A10 | Security | **Proven by tests** | ACL isolation (a device publishes and subscribes only to its own topics), malformed and truncated packets, a stranger holding the port is dropped, no credential in logs or views, proxy screening of addresses, credentials, firmware and the OTA channel, the feeder-never-relayed rule. **Not independently reviewed or penetration-tested**; no CSRF surface is added (the panel's authentication, ADR-0011/0016, applies) |
| A11 | UI freshness | **Partly** | an unseen device is "waiting", a silent one "offline", unsupported controls are absent (`test_petlibro_ui`, `test_petlibro_runtime`); **the JS is string-checked, not run in a browser**, apart from the earlier headless run of the wizard |
| A12 | Deployment and rollback | **Documented here; not rehearsed** | the steps above follow from the code and the file list; a full forward-and-back on a real install has not been done |
| A13 | Polar and beta | **Proven by tests** | the Polar has no portion range, so no plan, no Feed Now and no control; every other non-fountain model is `reported`; a feeder never receives cloud messages in relay (`test_petlibro_upstream`). No unattended Polar feeding is claimed |

### What this does not show

- **Nothing here has run against Petlibro's real cloud.** Proxy `observe` and `relay` are fixture-tested against a
  fake cloud; the first real run needs the owner's go-ahead, and the relay allowlist is a guess until observe has
  shown what the cloud sends.
- **No feeder** (One RFID, Granary, Polar, Air) has been connected: their handlers are built from another project's
  notes and are `reported`.
- A02, A04, A08, A09 and A12 are open for a rehearsal on a real Home Assistant install; the 2026-12-08 hardware run was a
  single fountain.
- The entity removal of 3.22.1 (LPW-161) is fixture-tested with a fake publisher, not run against a real Home Assistant.

Moving from Petlibro Local: see [PETLIBRO_MIGRATION.md](PETLIBRO_MIGRATION.md).
