# Third-party material

LocalPaw is GPL-3.0 (see `LICENSE`). Protocol facts, payload shapes and behaviour observed by other
projects are credited in `README.md`; this file records the **licence notices that must travel with any
code or substantial text taken from another project**. Nothing is copied from a project that has no
licence, or whose licence does not allow it (see `docs/REFERENCE_PROJECTS.md`).

## Bluetooth references (no code copied)

The accessory Bluetooth protocol in `addon/localpaw/devices/ble/` rests on protocol documentation and
behaviour published by [aavdberg/ha-petkit](https://github.com/aavdberg/ha-petkit) (MIT),
[slespersen/PetkitW5BLEMQTT](https://github.com/slespersen/PetkitW5BLEMQTT) (MIT) and, behind them,
[mr-ransel/petkit-ble-reverse-engineering](https://github.com/mr-ransel/petkit-ble-reverse-engineering). LocalPaw's
code and wording are its own; only protocol facts (frame layout, command numbers, the handshake) were taken,
and each is credited where it is used. If code from them is ever copied, its licence text moves into this file
first.

## Other Petlibro references (facts only, no code copied)

[jjjonesjr33/petlibro](https://github.com/jjjonesjr33/petlibro) (GPL-3.0, commit `132e68d`) and
[Dr-Crow/plaf203](https://github.com/Dr-Crow/plaf203) (MIT, commit `f3a1633`) were read for field names and models
(LPW-156, `docs/protocols/petlibro.md`). Nothing from either is in the code, so no licence text travels with it; if any is
ever taken, its licence moves into this file first.

## petkit-local fork by ly2xing (W7H watchdog keep-alive)

- Project: https://github.com/ly2xing/petkit-local, a fork of alex-so-3/petkit-local; licence GPL-3.0, the same as LocalPaw.
- What is adapted (LPW-246): the camera watchdog keep-alive in `addon/localpaw/patchers/common.py` (`CAMERA_FEEDER_BLOCK`:
  the shell loop and the 12468 (0x30b4) counter offset, and the rule to give it only to the model it was measured on). Reported
  there on a W7H at firmware 456 (upstream issue #79). Not run here.
- Also followed (LPW-248): a failed go2rtc stream probe is retried after 45 s instead of being trusted for 10 minutes
  (`addon/localpaw/media/go2rtc.py::PROBE_RETRY_SECONDS`). Its `logSwitch` seeding for fountains is deliberately not adopted.

## petlibro-local (Petlibro support)

- Project: https://github.com/smcneece/petlibro-local
- Licence: MIT, copyright (c) 2026 Shawn McNeece
- Pinned reference commit: `824ba30c4749709e307b176ca7ae0e03474a9e03` (2026-12-04,
  "Credit vggonz for v2026.12.2"); re-pin deliberately, never float.
- Code adapted from it: `addon/localpaw/manufacturers/petlibro/water_cap.py` is `addon/app/water_cap.py` at
  `e697f6d` (release v2026.12.5, 2026-12-22), repackaged with its logic and constants unchanged (LPW-194).
- Also followed: its per-device `name`, `room`, `variant` and `calibrated_grams_per_portion` settings
  (`addon/app/storage.py`), in `addon/localpaw/manufacturers/petlibro/device_settings.py` (LPW-114).
- Also adapted: `addon/localpaw/manufacturers/petlibro/display.py` is `addon/app/display_matrix.py` and
  `addon/app/animations.py` (the font, the icon bitmaps, the text scroller, the sprites and presets) plus the
  `DISPLAY_MATRIX_SERVICE` message shape from `addon/app/devices.py`, repackaged with the pixel data unchanged (LPW-107).
  `display_library.py` follows its `storage.py` icon and animation library (limits and shapes), and the display
  hours in `feeder.py` follow its `_send_feeder_hours` (the message shape the vendor app was captured sending).
- Also followed: custom feed sounds (`audio.py`, `feeder.py::set_feed_sound`; LPW-218) follow its `main.py` audio flow:
  the name rule, the size cap, refusing playlist-style heads, converting with ffmpeg to AAC in ADTS at 44100 Hz stereo,
  serving the file from a plain-HTTP address, and pushing `audioUrl` with `enableAudio`. The listener is the device API
  rather than a separate port.
- Also followed: the Polar's controls (`polar.py`; LPW-109) port its `polar_control.py`: the feed-now plan (manual plan id,
  local time, `feedNowState`), the stop, lid and plate messages, the plate range of 1 to 3, one feed at a time, spaced plate
  moves, and the test duration used until a unit is chosen. It marks them early beta; so do we.
- Also followed: the fountain's flow writes (`dockstream.py::_flow_bundle`; LPW-225) follow its `_bundle_flow_settings`
  (issue #42): `useWaterType`, `useWaterDuration` and `useWaterInterval` always travel together, and 15 minutes fills a
  count nobody reported. Unlike it, an intermittent fountain with no reported minutes is refused rather than sent 15.
- Also followed: the Smart flow mode (`dockstream.py::SMART_MODELS`; LPW-226) follows its `FLOW_MODES` and
  `flow_mode_options` (`useWaterType` 2, offered only on the Dockstream 2 Cordless or a fountain already reporting it).
- Also followed: sound hours (`feeder.py::_sound_hours`; LPW-106) follow its `_send_feeder_hours` in `devices.py` for the
  `sound` prefix (the message shape and the unwrapped `soundTimes` the vendor app was captured sending), and the
  display messages repeat `soundTimes` as its `_set_display_switch` does.
- Also adapted: `addon/tools/petlibro_wifi_setup.py` (LPW-240) is `tools/wifi_setup.py` (adbsmith's work in that project): the
  setup message recorded from the Petlibro app, and the check that the address really is a device in setup mode before the Wi-Fi
  password is sent. Its `--learn` mode is left out; LocalPaw's own broker needs no login copied across. Early beta, as there.
- Also followed: Run schedules and Skip next feeding (`plans.py`, `runtime.py`; LPW-206) follow its `schedules_paused`
  (a paused feeder is sent an empty plan while the stored plan is kept; `storage.py`, `devices.py::send_feeding_plans`)
  and its per-plan `skipEndTime` (the end of the skipped run's local day, the vendor app's own rule;
  `ha_mqtt.py::plan_skip_end_ms`), with LocalPaw's own checks added (a stored plan is required, a refused change is
  undone, a repeated skip skips nothing more).
- Also adapted: the Luma litter box (`luma.py`; LPW-219) is `addon/app/luma.py` (the kept fields, the activity, bin, fault and
  filter rules, and the visit and cleaning tracker), itself built on mkshb's notes and captures
  (https://github.com/mkshb/petlibro-mqtt, MIT, firmware 1.0.21) and the router setup in its issue #20. Status only: we
  send it a state request, the NTP answer and the start-up ack, nothing else.
- Also followed: a fountain's owner figures (`device_settings.py`, `dockstream.py`, `drinks.py`; LPW-228) follow its
  per-device `empty_weight_grams`, `low_water_grams` and `min_drink_grams` and its `water_level.py` (the empty container's
  weight comes off the scale before water or a low-water level is read, 600 g on the two measured Dockstreams), kept as
  settings that are never sent. Unlike it, nothing is taken off a model nobody has measured unless the owner says so.
- Also followed: the clock correction threshold (`clock.py`, `device_settings.py`; LPW-224) follows its
  `clock_correction_threshold_secs` setting (v2026.12.4, reported by maslygan: a feeder 28 s slow after a power cut stayed 28 s
  late at every meal), with the same default of 30 s. Here it is per feeder rather than one value for all, and kept in
  LocalPaw.
- Also adapted: collar pairing (`pairing.py`; LPW-223) is the flow and safeguards of `_rfid_discover`, `_rfid_add`, `_rfid_run`
  and `_rfid_close` in `addon/app/devices.py` (v2026.12.4, from maslygan's PR #40, run on a One RFID, firmware 3.0.72):
  the discovery, one-tag add and same-`msgId` STOP, reply matching by `cmd` and `msgId`, strict `code` and tag checks, STOP on
  every way out, one pairing per feeder, and the owner check. Repackaged without its storage or web layer.
- Also read, not copied: `addon/app/storage.py`'s data file (`petlibro_local.json`) and its entity keys, by
  `addon/localpaw/manufacturers/petlibro/migration.py`, to import a user's plans and upkeep (LPW-113).
- Used for: the Petlibro MQTT protocol notes in `docs/protocols/petlibro.md` (rewritten in our own words and
  graded), and, when Petlibro support is implemented, protocol handling written against those notes with
  that project's handlers as the reference. Any file that contains code adapted from it says so in its header
  and the commit message names the source file and commit. The project credits further contributors (rgnv,
  gianlucariccobono, MikeFez, vggonz and the owners whose captures it cites); this repository does too, wherever
  their findings are used.

The licence text, as published at the pinned commit:

```
MIT License

Copyright (c) 2026 Shawn McNeece

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Home Assistant Bluetooth route (LPW-145)

The `localpaw_ble` integration's connection habits (wait for a connectable advertisement, service-cache connect with
retries, a pause after enabling notifications, one GATT-cache refresh) follow what `phldgmn/ha-petkit-ble` and
`aavdberg/ha-petkit` (both MIT) found reliable. No code was copied; it uses Home Assistant's `bluetooth` component and
`bleak-retry-connector`.
