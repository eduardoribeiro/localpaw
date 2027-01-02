# Changelog

## 3.80.1

- **The device drawer's header follows its device (LPW-178).** The status, connection and "heard" line at the top of an open drawer was painted once, when the drawer opened, so a device that went offline, came back or moved to MQTT kept its old status there until the drawer was closed and reopened. It now updates with the cards.
- **Photos for the YumShare Dual-Hopper and the Dockstream 2 Cordless (LPW-186).** A D4SH card asked for `d4sh.png`, which did not exist, and fell back to a line icon with a 404 in the log; the Petlibro Dockstream 2 Cordless had no photo either. Both now show the product.

## 3.80.0

- **An opt-in estimate of what a D4 ate and what is in its bowl (LPW-250).** A D4 has no scale and sends no eating event, so this measures nothing: it is your assumption turned into a number. Switch on **Estimate Eaten Food**, set **Assumed Eating Delay** (5 to 480 minutes, default 60), and food a feed dispensed is counted as eaten that long after the feed and as in the bowl until then, in the **Estimated Eaten Today** and **Estimated Bowl Remaining** sensors (grams, using your Grams Per Portion). Press **Bowl Cleaned** when you empty the bowl: what was assumed still in it is discarded, not counted as eaten. Off by default, D4 only, refreshed with each state report. Not checked against anything, because the D4 has no app record and no eating signal.

## 3.79.0

- **A D4 counts what it dispensed in portions, and in grams you set (LPW-250).** A D4 reports `real_amount` in tenths of a portion (a one-portion meal comes back 10; the signup's `factor: 10` is the divisor), so "Total Dispensed (g)" was right only for a 10 g portion. New **Portions Today** sensor and **Grams Per Portion** control (default 10, the PetKit app's figure, 1 to 30 in 0.5 steps); Total Dispensed now reads portions times that figure and follows a change at once. D4 only; the other feeders are untouched. Reported on one D4. Estimated eaten and bowl-remaining are not part of this: the D4 sends no eating event.
- **A single-hopper feeder's "Schedule a feed" offers one amount (LPW-253).** The one-off feed row and the list of waiting feeds always showed Hopper 1 and Hopper 2, even on a Fresh Element Solo or a D4H, which have one hopper. Only the two-hopper models (D4S, D4SH) show both now; the others get a single Portions field.

## 3.78.0

- **A D4 shows its uptime, DC voltage and the time to its next meal (LPW-249).** From a 200 h capture of a D4 (firmware 1.255): `runtime` and `DCV` were already in its state but had no entity, and its free-text `other` field carries `cntd:`, a countdown in seconds that lands on the next scheduled meal. Three new diagnostic-style sensors for the D4 only (Uptime, DC Voltage, Next Meal In). Reported on one device; the rest of `other` is not interpreted.

## 3.77.0

- **Pick the Home Assistant notify service from a list (LPW-245).** Setup > Notifications > Home Assistant now offers the `notify` services your Home Assistant has (your phones and other targets) as you type, instead of making you remember `mobile_app_phone`. A name that is not listed can still be typed, and outside the add-on the field stays a plain text box.
- **A D4's "Food Low" showed a problem when it had food (LPW-244).** The D4 reports `food` 1 with food in the hopper, as its owner's report and upstream's issue #70 both show, and the entity read it as "low". It now reads low as `food` 0, for the D4 only; the D4S, D4SH and D4H are unchanged. The flip to 0 on an empty hopper has not been seen here yet.
- **A W7H's local camera stream no longer drops every minute (LPW-246).** The firmware watchdog kills the local streamer once its liveness counter climbs to 60, because that streamer never resets it. For a W7H with the camera patch, the boot wrapper now also resets that counter every 10 seconds (the fix comes from a petkit-local contributor, issue #79). Reported working on a W7H at firmware 456 and not run here, since nobody here has one; other models are untouched. Re-apply the camera patch on the device to get the new wrapper.
- **A camera that blipped is back in go2rtc within a minute, not ten (LPW-248).** A failed stream probe was trusted for 10 minutes, so a device that was mid-reboot or briefly busy stayed out of go2rtc long after its stream recovered. A failed probe is now retried after 45 seconds; a successful one keeps the long answer. From a petkit-local contributor's fork.

## 3.76.0

- **Put a Petlibro device on your Wi-Fi without the app (LPW-240).** `addon/tools/petlibro_wifi_setup.py` gives a new or reset device your Wi-Fi details and the address of LocalPaw over its setup hotspot, from adbsmith's script in Petlibro Local. Early beta: its author ran it on one RFID fountain and nobody has run it here. It is a tool you run yourself, not part of the add-on.
- **Petlibro devices that register with BINDING are answered (LPW-238).** A device that has just been set up sends `BINDING` on its `system` topic and expects `{"cmd":"BINDING","code":0}` back: without it an RFID fountain hangs up after 20 seconds and returns to setup mode, and newer camera-feeder firmware (3.1.49 and later) is reported to wait for it before it starts. LocalPaw now answers, keeps the firmware and hardware versions the message carries, never tells a Luma anything, and keeps the owner's Petlibro account number out of logs. From Petlibro Local v2026.12.7; not yet confirmed on hardware here.
- **Dockstream RFID fountain: the empty container no longer counts as water (LPW-239).** This model weighs its container with the water (about 711 g empty, measured by one owner for Petlibro Local), so Water level read about 711 ml too high and a low-water level could not be reached while the container was on. LocalPaw now takes 711 g off by default and treats the default low-water level as water left; the Empty container weight and Low water level settings still win. **Water remaining for this fountain drops by about 711 ml once after updating**, so check any automation that compares it with a number, and a Low water level you raised to make up for the container.
- **A CTW3 or W5 fountain now raises card alerts and notifications (LPW-241).** The Devices card's "Needs attention" and the notification layer both looked for the entity keys the PetKit-cloud fountains publish, and a Bluetooth fountain publishes different ones, so low water, a filter to replace, a low battery or a breakdown on a CTW3 or W5 never showed and never sent anything. They now do. A breakdown is a fault, which stays off in Settings > Notifications until you turn it on.
- **Notifications and Bluetooth settings showed "not available" in the panel (LPW-243).** The panel is its own application, and the notifier and the Bluetooth settings were only handed to the device API, so Setup > Notifications answered 409 and the Bluetooth set-up screen could not save. Both are now passed to the panel.

## 3.75.0

- Settings > Connection now has the device broker's TLS switch and port. They are saved at once and used the next time LocalPaw starts, and the page says when a saved value is still waiting for a restart (LPW-232).
- **Notifications: ntfy and Home Assistant channels, a settings API and Send test (LPW-235).** A message can now go to an ntfy topic (priority follows severity, optional token) or to Home Assistant, as a persistent notification that updates instead of stacking or through a `notify.<service>` you name (only as the add-on, with the Home Assistant API access it already asks for). `GET`/`PUT /api/notifications` read and change the channels and the rules (which kinds, which devices, tell me when it clears) and `POST /api/notifications/test` sends a test through one channel. A destination's address and token are accepted but never returned or logged. The panel screen follows (LPW-236).
- **Notifications screen in the panel (LPW-236).** Settings > Notifications adds, edits, removes and tests the places messages go (webhook, ntfy, Home Assistant) and chooses which conditions you hear about and whether a clearing is announced too. An address or token you saved is never shown again; leave the field blank to keep it. Nothing is sent until you add a destination.
- **PetKit notifications (LPW-237).** PetKit devices and their Bluetooth accessories now feed the notification layer: a full waste bin, an empty hopper, low water, a filter to replace, a low battery, low liquid, and a device that has gone quiet, judged by the same rules as the device cards so a card and a message never disagree. Nothing is sent until you add a destination in Settings > Notifications. A full waste bin and a jammed food door are now on by default, as ADR-0019 says.
- **Home Assistant Bluetooth route says when Home Assistant is not ready (LPW-234).** A 502, 503 or 504 while Home Assistant restarts now reads "Home Assistant is not ready (it is starting or restarting)" and is retried on the next reading, instead of a raw handshake error.

## 3.74.0

- Settings > Connection now has the Home Assistant broker address, port, user and password. Saving reconnects at once, the password is never shown again, and Reset goes back to the add-on options (LPW-232).

## 3.73.0

- **Settings > Connection: the device addresses and the MQTT signature check can be set from LocalPaw (LPW-232).** The API address a device calls and the media upload address are now fields with Save and Reset, and the MQTT sign-in check is a switch. A change applies at once (the next device call is told the new address; the broker enforces the signature from the next connection) and is kept across restarts. An address a device could not use is refused with the reason: it must start with http:// or https://, cannot be localhost or a loopback address, and the media address has no path. Saving an address, and turning the signature on, ask first. Reset goes back to the add-on's option. The API address also reaches the two places that read it once at startup (the MQTT bridge and the sound address Petlibro feeders fetch). Network ports stay in the add-on's Network settings.
- **Settings > General: Reset now goes back to the add-on's own value (LPW-232).** In the first release of the General section the panel was not given the add-on's starting values, so Reset on the log level and the offline timeout went back to the built-in defaults (INFO and 180 seconds) rather than what the add-on's options said.
- **Settings has a General section with the log level and the offline timeout (LPW-232).** Both are add-on options that can now be set from LocalPaw itself. A change applies at once, with no restart (the offline watchdog reads the timeout every round), is kept across restarts, and shows whether the value was set here or comes from the add-on's option. Reset goes back to the add-on's option. A value outside what the add-on allows (a log level that is not one of DEBUG, INFO, WARNING and ERROR; a timeout outside 30 to 3600 seconds) is refused, and a bad value in a hand-edited overrides file is ignored. `POST /api/settings` takes the two keys and a `reset` list, and answers with a `general` block. Network ports and the panel sign-in stay in the add-on's configuration. More options follow in the next releases.
- **Panel: a Settings switch can be clicked again (LPW-233).** The switches on Diagnostics (capture), Cloud proxy and a few other Settings rows did not toggle when you clicked the visible switch, because the checkbox behind it had no size. It now fills the switch, so a click lands on it; the older switches built inside a label are unchanged.

## 3.72.0

- **Bluetooth settings in the panel (LPW-231).** Setup > Connection > Bluetooth now holds the proxy address, port, key and password, the Home Assistant route and its token. Saving applies at once with no restart; the add-on's options stay the starting values and what you save wins. Secrets are never shown again. The accessory's Connection card button now reads "Read it directly" and says where to turn the route on.

## 3.71.0

- **Bluetooth accessories through Home Assistant's own Bluetooth, early beta (LPW-145).** A new companion integration, LocalPaw Bluetooth (`custom_components/localpaw_ble`, installed with HACS), lets LocalPaw reach a CTW3 or W5 through the adapters and ESPHome proxies Home Assistant already uses, which LocalPaw cannot share directly. Turn on `ble_homeassistant` (the add-on now asks for Home Assistant API access; restart the Supervisor so it re-reads `config.yaml`). Not yet run on hardware. See `docs/BLUETOOTH_HOME_ASSISTANT.md`.

## 3.70.0

- **Pair a collar to a One RFID feeder from LocalPaw (LPW-223, early beta).** In the feeder's Settings, pick a pet (or none), press *Pair a collar* and hold the collar flat against the front of the feeder: LocalPaw reads and pairs it, then gives the pet the tag as a Petlibro link, so no Petlibro app is needed. A collar paired before (for example in the Petlibro app) stops opening the lid once another is paired; the panel says so first. Ported from Petlibro Local, whose author ran it on a One RFID; it has not been tried here.
- **Clock correction threshold for Petlibro feeders (LPW-224).** A new *Clock correction threshold* number (5 to 300 seconds, per feeder, Home Assistant and the panel) sets how far off a feeder's clock may be before LocalPaw sets it. It was fixed at 30 s, so a feeder that came back 28 s slow after a power cut stayed 28 s late at every meal. 0 means the default (30 s), so nothing changes until you set it. The Polar, whose clock is never set, has none.
- **Calibrate scale button for Petlibro fountains (LPW-227, early beta).** A *Calibrate scale* button (Home Assistant and the panel) zeroes a fountain's scale with `WEIGHT_CLR_SERVICE`, and a *Scale calibration* sensor shows the device's answer (zeroed, or container on scale). Take the water container off first. The message and reply codes come from one example in Petlibro Local's notes, so they are graded inferred.
- **Fountain figures you can set (LPW-228).** Three new number entities per Petlibro fountain (Home Assistant and the panel): *Empty container weight* (a measured figure gives a *Water remaining* sensor in mL), *Low water level* (grams of water left, container taken off) and *Smallest drink counted* (a lower value counts a kitten's small sips). 0 means the default, so nothing changes until you set one. They are kept in LocalPaw and never sent to the fountain, and a Petlibro Local import now carries its three figures over.
- **Pets > Links no longer says Petlibro support is coming (LPW-230).** Petlibro is supported, so the row now reads "Tuya and others". Choosing Petlibro asks for the RFID tag on the collar and says where to find it (the "Last drink tag" sensor on the fountain's page); other services keep a plain id field.

## 3.69.0

- **Polar wet-food feeder controls, early beta (LPW-109).** A Polar can now serve plate 1, 2 or 3, stop a feed, open or close its lid and move its plate, from the panel and from Home Assistant, ported from Petlibro Local's tested rules. A plate other than 1, 2 or 3 is never sent (it makes the motor run on), only one feed runs at a time, nothing is retried, and the serve duration is the harmless test value of 1 until you pick its unit (seconds or minutes) from the feed you watched. Plans are still not written. Not run on a real Polar by us: stay near the feeder.
- **Petlibro dispenses and drinks in the shared history (LPW-159).** A One RFID or Granary dispense (what came out, what was asked for, scheduled or manual, and how it ended) and every fountain drink (amount, seconds, and the pet its tag belongs to) are now kept in the shared history next to PetKit's, filed as the device reported them at the time LocalPaw received them, with their grade ("reported") in each row. Nothing is counted from them: no visit, cleaning or feed total is projected. The Polar, the Air and the camera Granary are not filed until their reports have run on real hardware.
- **Luma litter box, status only (LPW-219, early beta).** Enrol a Petlibro Luma (PLLB001) by ticking "This is a Luma litter box" and see its activity, cat inside, waste bin full or missing, litter low, faults, filter days, visits today, and the last visit and cleaning in Home Assistant and the panel. Ported from Petlibro Local; nothing that moves the device is ever sent to it, and it has not been tried on a cat here. Its router rules differ (redirect 1883, reject 8883): the wizard says how.
- **Smart flow mode for the Dockstream 2 Cordless (LPW-226).** The cordless fountain's third flow mode, Smart (its radar mode), can now be read and chosen, in the panel and in Home Assistant. Only the cordless model offers it, plus any fountain that already reports it so its state stays valid; every other model is refused it. It is sent with the flow mode and both minute counts together, and a relayed cloud command can set it on a cordless only. Taken from Petlibro Local, which offers it the same way; not run on a cordless here.
- **Fountain flow changes now reach a Dockstream 2 (LPW-225).** A Dockstream 2 acknowledges a flow write that carries only one of its three flow fields and then ignores it, so switching to continuous or changing the on or off minutes could look sent and change nothing. Every flow write now carries the flow mode and both minute counts together (found by Petlibro Local on a real fountain). A fountain that never reported its minutes gets the app's 15 minutes for the one nobody set, only while it stays continuous; an intermittent fountain whose minutes are unknown is asked to have them set first instead of being sent a count nobody chose.

## 3.68.0

- **Petlibro devices have a Timeline tab (LPW-221).** A Petlibro fountain or feeder's drawer now has the Timeline tab PetKit devices have: one local day (a date picker with previous, next and Today), newest first. A fountain lists its drinks with the pet when the tag is a pet's (or "Not assigned" and the tag), the amount and how long it took; a feeder lists the dispenses it reported, with the portions that came out against the portions asked for, why it fed (the schedule, Feed now, …) and how it ended (OK, Short, Failed, Busy), failed ones included. Feeds are kept in a new small log of LocalPaw's own (`petlibro_feeds.json`, 60 days, like the drink log); a feeder repeats a dispense event until it is acknowledged and the repeats are one row. Everything is shown **as the device reported it**, filed by LocalPaw's clock when it arrived, and nothing is counted or put in the shared history, because what a feeder's events mean is not yet verified on hardware (LPW-159). The day is cut at local midnight, so a 23-hour day is not 24. It is a tab of its own rather than the shared Timeline, which is built around PetKit visits and media. Clock corrections are not listed (they are not recorded). `GET /api/petlibro/timeline?serial=&date=`. Not tried on a real feeder or an RFID fountain (LPW-221).
- **Petlibro feeders: edit the feeding plan in the panel (LPW-222).** A feeder's drawer has a **Feeding plan** block under Settings: meals with a time, the weekdays, the portions (with the grams when you have set a grams-per-portion figure) and an on/off switch, plus Add meal and Remove. Times are local to the zone the add-on reports. Edits are a draft that survives the panel's refresh; **Save** keeps the plan in LocalPaw and says plainly that the feeder is unchanged, and **Send to feeder** (which asks first, and is off for an unsaved plan or an offline feeder) replaces the plan the feeder holds. **Skip next** on a meal skips only its next run. It uses the existing plan API (`GET`/`PUT /api/petlibro/plan`, `POST /api/petlibro/plan/send`, `POST /api/petlibro/schedules`), so Home Assistant's Run schedules and Skip next feeding switches show the same plan. Not tried on a real feeder from here (LPW-222).

## 3.67.0

- **Petlibro RFID fountains: who drank, and for how long (LPW-103).** The fountain drawer has a **Who drank** block: each tag seen at the bowl with the pet that owns it (or "Not assigned" and the tag, so it can be given to one), drinks and water today, the last drink with its amount and duration, and the last seven days. Home Assistant gets **Last drink duration** (seconds) next to Last drink, Last drink amount and Last drink by; it appears only when the fountain said how long, because 0 means "not said", not an instant drink. The drinking sessions themselves, the tag-to-pet link and the per-day counts shipped earlier (LPW-194, LPW-111); this adds the duration and puts the per-pet figures in the panel. A newer firmware's `WATER_CAP_EVENT` bursts and the older `WEIGHT_CHANGE_EVENT` both feed it. Hardware-gated: no RFID fountain here yet (LPW-103).
- **Petlibro existing-broker mode (LPW-15).** If your Petlibro devices already reach a broker you run (Mosquitto, with a DNS override or router rule from another tool), LocalPaw can join it as a client instead of running its own: set `petlibro_use_ha_broker: true` for Home Assistant's broker, or `petlibro_broker_host` (with port, user, password and TLS) for another. There is no port to map, no router redirect, and nothing changes for the devices; LocalPaw never touches the broker's settings, so it never restarts one a device is connected to. The same adapter runs on either link. Because that broker authenticates the devices, LocalPaw listens only to a serial you enrol (the *Add a device* wizard says so in this mode) and ignores every other; no device login is learned, so Petlibro proxy mode is not available for a device enrolled this way. The broker's user needs to read `dl/#` and publish to the devices' `dl/…/sub` topics. A standalone run takes `LOCALPAW_PETLIBRO_BROKER_HOST`, `_PORT`, `_USERNAME`, `_PASSWORD` and `_TLS`. Written from ADR-0013 decision 4 and untested against a real Mosquitto with a device: hardware-gated (LPW-15).
- **Petlibro devices in the panel show every setting and action Home Assistant has (LPW-210).** The drawer was built before most of the Petlibro work and showed a fountain's Pump and Light and a feeder's Feed now, nothing else. It is now built from the entities the server lists for the device, the same table and the same state Home Assistant is announced from, so the two cannot drift apart again: the State block shows every sensor (water, filter, battery, last fed, next meal, …); Controls and Settings hold the switches, numbers, selects and times (flow mode and minutes, light hours, volume, indicator light, Buttons Lock, display and sound hours, upkeep intervals, Run schedules, Skip next feeding, …); Actions gain the maintenance buttons (Mark cleaned, Reset filter, Desiccant replaced, Send feeding plan, …). A new `POST /api/petlibro/entity {serial, key, value}` applies Home Assistant's own parsers and command path, so a value the device would be refused is refused with the same words. The raw readings moved to the Advanced tab. The Timeline tab and an editor for the feeding plan are not part of this and are tracked separately.

## 3.66.0

- **Petlibro feeders: custom feed sounds (LPW-218).** Upload a clip (any format ffmpeg reads, up to 15 MB) and have a One RFID, a Granary or a Granary camera feeder play it when it dispenses. The clip is converted once to what the feeders play (AAC, 44100 Hz stereo, as Petlibro Local does) and served over the device API's plain HTTP port, because a feeder fetches its sound itself and does not take the TLS bucket. New panel API: `GET`/`POST /api/petlibro/sounds` (multipart `name` and `file`), `DELETE /api/petlibro/sounds/{name}` and `POST /api/petlibro/sound {serial, name}` (an empty name restores the feeder's own sound). A One RFID takes the two fields (`audioUrl`, `enableAudio`); a Granary takes them inside its settings bundle. Names are lowercase letters, digits, `-` and `_`; playlist files are refused and ffmpeg is not allowed to open anything but the uploaded file. It needs the device API address (`api_url`) to be one the feeder can reach. The upload and push flow follow Petlibro Local's, and are hardware-gated until a feeder is seen fetching the file (LPW-218). A panel screen for it is not part of this.

## 3.65.0

- **Petlibro feeders: food refill reminder, backup battery low and food door jammed (LPW-105).** A One RFID, Granary or Granary camera feeder gets a fourth upkeep item next to desiccant, bowl and housing: **Food refill** (days remaining, due, a **Food tank filled** button and an interval, 14 days by default), a calendar backup for the hopper sensor, which is not always right. Every feeder that reports its battery gets **Backup battery low** (20% or under; 0 is read as unknown), and a feeder with a lid gets **Food door jammed**: the feeder's error code 2032 (a pet blocking the door from closing, from one capture in Petlibro Local) turns it on, and the next time the lid is seen closed turns it off; no other error code is read as a jam. All four, and "On battery power", are alert conditions for the notification layer. A Petlibro Local import now also carries its food refill interval and last-filled date. The jam code comes from a single capture on one feeder: hardware-gated (LPW-105).
- **Petlibro One RFID: sound hours (LPW-106).** The feeder's sound can be limited to a window from Home Assistant: **Sound hours** (All day or Custom hours), **Sound on time** and **Sound off time**, next to the display hours. It goes out as the single message the vendor app sent (Petlibro Local's capture): the switch on, the aging type, both times with their UTC twins and `soundTimes` (end minus start, not wrapped past midnight), with the feeder's own `audioUrl` repeated so a custom sound is not lost. The display messages now carry the sound window too, as the vendor app's do, instead of leaving it for the feeder to reset. The Granary, the Granary camera feeder, the Air and the Polar have no such controls. The shape comes from one capture on a One RFID: hardware-gated (LPW-106). Custom feed sounds (upload or record) are not part of this.
- **Petlibro feeders: Run schedules and Skip next feeding (LPW-206).** A feeder with a stored plan gets a **Run schedules** switch and a **Skip next feeding** switch in Home Assistant, and `POST /api/petlibro/schedules` does the same (and can skip any one meal). Pausing sends the feeder an *empty* plan and keeps the stored meals, so resuming sends them back; a feeder that reboots while paused is answered with the empty plan, so the pause holds. A skip is the plan item's `skipEndTime`, the end of that run's local day, and the feeder drops it by itself; asking to skip twice never skips a second meal. A paused feeder has no meal due, so a clock correction is not held for one. A pause or skip the feeder refuses, or cannot be reached for, is put back, so Home Assistant shows what the feeder holds. Pausing needs a plan stored here (it erases the feeder's own plan, and only a stored one can be sent back). Both mirror Petlibro Local's behaviour on hardware, but nothing here has confirmed a feeder accepts an empty plan: hardware-gated (LPW-206), and the panel controls come with the Petlibro panel work (LPW-210).

## 3.64.1

- On a phone, the Add device wizard's brand choice is a list of full-width rows (logo, name, tag) instead of three squeezed tiles.

## 3.64.0

- **Portion calibration for PetKit and Petlibro feeders (LPW-155, ADR-0017).** Settings → Preferences has a new **Portion calibration** card listing every feeder. **Calibrate** opens the design's three-step dialog: zero a bowl on a kitchen scale, let the feeder drop one portion into it three times, enter the three weights in grams, and LocalPaw stores their average as grams per portion, labelled **Calibrated by you**. **Recalibrate** and **Remove** change or clear it. A PetKit feeder you have not calibrated shows PETKIT's own figure (about 10 g per portion, varying with kibble size and density) as an **Estimate**, never as your measurement; a Petlibro feeder says it is not calibrated, because LocalPaw has no figure for it. It is display only: nothing is sent to a feeder and no entity changes. `GET`/`PUT /api/calibration` read and write it (a PetKit feeder's value in `portion_calibration.json`, a Petlibro feeder's in its own device settings, where its cards already show grams once calibrated). Also: a dropdown row in Settings now fits a phone's width instead of running past its card.

## 3.63.1

- **Panel: the Add device wizard follows the design's frame and stepper (LPW-213).** The dialog is wider (880 px, full screen on a phone) and divided into a header, a scrolling body and a footer. Its title is the chosen method's name, and the stepper is a row of numbered circles joined by lines (the current one filled, finished ones a check) that counts only that method's own steps, not the Brand and How choices before them. Back and Next carry the design's chevrons. The text of every step is unchanged.
- **Panel: the sign-in page follows the design (LPW-214).** The house-and-paw logo and the "Local Paw" wordmark sit above a card holding the title, a short explanation, the token field (with its hint) and a full-width Sign in button, and a line underneath saying everything stays on your network. Problems now appear in the panel's own red banner with the field marked invalid, and say which problem it is: an empty field, a token that was not accepted, too many attempts (the form locks for the five minutes the server blocks that address), no valid token configured on the server (it names the `panel_token` option), or LocalPaw not reachable. The text is written for how sign-in really works (the `panel_token` option, at least 24 characters, kept in the browser for 7 days), not the design's sample text about an `lp_` token shown in settings or the log.
- **Panel: an empty Devices page is just the "Add a device" card, and an offline device says its readings are old (LPW-215).** With no devices the big "No devices connected yet" panel is gone; the page shows only the Add a device card, as the Pets page already does. An offline device whose card still shows values now carries a "Readings are old" notice and "(old)" beside each value, as in the design, so the last-known numbers are not mistaken for current ones.
- **Panel: on a phone inside Home Assistant the bottom tab bar is no longer twice as tall as it should be (LPW-216).** The bar added the phone's bottom safe-area inset as padding, which is large inside Home Assistant's frame (its own navigation already sits below the page), leaving a wide empty band under the tab labels. Inside Home Assistant the bar is now just its 56 px; outside it (a browser or the home-screen app) it keeps the inset so the home indicator does not cover it.

## 3.63.0

- **Petlibro: name, room, colour and calibrated portions per device (LPW-114).** `PUT /api/petlibro/device` sets a
  device's name, room, colour (a product photo, when one exists for it) and the grams of one portion as the owner measured
  it. The name and room reach Home Assistant as the device's name and suggested area, and the Devices page card shows
  them. A feeder's amount stays in portions until it is calibrated, then also shows grams labelled "calibrated by you"
  (ADR-0017: display only, never sent to a device, no built-in grams per portion). Following Petlibro Local's per-device
  settings. The panel's Edit device form is still to come. Fixture-tested only, so graded `reported`.
- **Panel: a Bluetooth accessory's retry line no longer breaks its drawer (LPW-190).** The "LocalPaw tries again in …" and "Next reading in …" lines (added in 3.17.0) called a helper the device drawer never imported, so opening an accessory that had a retry or next-reading time raised an error. The helper is now exported and imported.

## 3.62.0

- **Petlibro One RFID: display hours and your own icons and animations (LPW-107).** Three new Home Assistant entities
  set when the display is on (Display hours: All day or Custom hours, with an on and an off time), sent the way the
  vendor app does it (display off, then on a second later, times kept). Icons you draw (5 rows of 12 columns, up to 12)
  and animations you build (1 to 140 frames, speed 1 to 10, up to 20) are saved by `POST /api/petlibro/display` and
  appear in the Display icon and Display animation selects within half a minute. Ported from Petlibro Local, credited
  in `THIRD_PARTY.md`. The panel's drawing editors are still to come (LPW-210). Fixture-tested only, so graded `reported`.
- **Petlibro: import from Petlibro Local (LPW-113).** `POST /api/petlibro/migration` reads Petlibro Local's data file and
  reports what moving would do: its feeding plans (converted from UTC to local meals), upkeep intervals and dates, its
  pets' collar tags, and for each entity it made whether Home Assistant keeps it, needs a rename, or LocalPaw has no
  equivalent. Naming `apply` serials writes the plans and upkeep into LocalPaw's own stores; nothing is sent to a device
  and its login is never read. A step-by-step guide with a rollback is in `docs/PETLIBRO_MIGRATION.md`. With `link_pets`, a LocalPaw pet
  of the same name gets its collar tag as a link (a pet is never created). A panel screen comes next. Fixture-tested only, so graded `reported`.

## 3.61.0

- **Petlibro RFID fountain: which pet drank, with a week of history per pet (LPW-111).** A pet already in LocalPaw owns
  an RFID tag by a **link** in its profile (manufacturer `petlibro`, reference = the tag), so there is no second pet
  store. Every drink now keeps the tag at the bowl; which pet it is is decided when read, so giving a tag to a pet
  also names its earlier drinks. The fountain shows **Last drink by** in Home Assistant (nothing when no pet owns the
  tag: it never guesses), and **`GET /api/petlibro/pets`** lists each tag seen per fountain with its pet (or `null`, so
  an unknown collar can be given to one), today's drinks and water, the last drink, and the last seven days. Not yet:
  a panel screen for it, the One RFID feeder's eating sessions, "hasn't eaten in N hours", or suggesting a tag for a
  pet; tags are linked by hand in the pet's profile. Graded `reported`; **hardware-gated**.

## 3.60.0

- **Petlibro One RFID: text, icons and animations on the LED display (LPW-107).** The feeder's 26 by 7 display can now
  show scrolling text (up to 20 characters), the built-in Heart, Dog, Cat, Elk and Salute icons, and six preset
  animations, from three new Home Assistant entities (Display text, Display icon, Display animation). Ported from
  Petlibro Local's display code, credited in `THIRD_PARTY.md`. The feeder never reports what it shows, so the entities
  show the last thing LocalPaw sent. Fixture-tested only (nobody here owns a One RFID), so graded `reported`; display
  hours, your own icons and the frame editor are still to come.

## 3.59.0

- **Petlibro Dockstream RFID fountain: drinks from older firmware, and the tag at the bowl (LPW-103).** An RFID fountain
  (PLWF305) on older firmware reports a finished drink itself (`WEIGHT_CHANGE_EVENT`: grams, seconds and the tags near
  the bowl); it now counts in Water today, Drinks today and Last drink like any other drink, with the same limits (5 to
  800 g, a repeat within 15 s ignored). The tag scanned most during a drink, from this event or from the newer firmware's
  water bursts, is shown as **Last drink tag**. Matching a tag to a named pet, and a per-pet history, wait for pets with
  RFID tags (LPW-111). Graded `reported`, from Petlibro Local; **hardware-gated**, nobody here has an RFID fountain.

## 3.58.0

- **Petlibro Air feeder: a light switch (LPW-207).** The Air (PLAF108) now has an **Indicator light** switch and no
  other setting (it has no volume and no Buttons Lock, and none is ever sent). Like the vendor app, LocalPaw sends the
  light with its hours: the on and off times as the feeder last reported them (08:00 and 20:00 until it has), each also
  in UTC at today's offset, `filterLedSwitch` on, and the window length when the light is on its schedule. Graded
  `reported`, from one capture (firmware 2.0.14) in Petlibro Local; **hardware-gated**, nobody here owns an Air.
- **Petlibro Polar wet-food feeder: read-only support (LPW-208).** A Polar (PLAF109) now shows what it reports: the
  **Feed step** it is at (GRAIN_THAW, GRAIN_START, OPEN_DOOR, finished), the **Last feed plate**, **Last fed** and
  **Last feed result**. Its feed report no longer goes through the dry-food decoder, which needs a portion count the
  Polar never sends and so always read a finished feed as failed. It is only watched: **no clock correction, no plan
  sent, and no command of any kind** (a plate outside 1 to 3 makes its plate motor run on, and the duration unit is
  unresolved), and its battery and power-type values (`electricQuantity` 0, `powerType` 1), which match nothing
  understood, are not shown. A message with a `linkId` is still never answered. Graded `reported` from Petlibro
  Local's notes, which has never run a Polar on hardware either: **hardware-gated**.
- **Petlibro feeders: the portion limits now follow Petlibro Local (LPW-108).** A One RFID takes up to **12** portions
  a meal or a Feed now, as the Petlibro app allows (it was held to 5). The camera Granary (PLAF203) and the Air
  (PLAF108) had no limit at all, so they could neither store a plan nor Feed now; they now take up to 5, the figure
  Petlibro Local uses for a model it has no number for. The Polar still has none: it has plates, not portions.
  A model with no portion range (the Polar) is no longer offered Feed now, Feed portions or Send feeding plan in Home
  Assistant, and is refused them. **Hardware-gated:** none of these limits has been tried on a feeder here.

## 3.57.0

- **Petlibro feeders in Home Assistant: Feed now, Feed portions and Send feeding plan (LPW-104).** A feeder gets a
  **Feed portions** number (1 to its model's limit; kept in LocalPaw, nothing is sent), a **Feed now** button that
  dispenses that many portions once, and a **Send feeding plan** button (the HA twin of `POST /api/petlibro/plan/send`).
  Feed now goes through the command path that already refuses a silent or already-feeding feeder, and it is never
  retried or queued. Home Assistant's publisher now **ignores any retained message on a Petlibro command topic**, so a
  stray retained `PRESS` cannot feed again at every reconnect. Not in this release: a Run schedules switch and a skip
  per plan (they would send an empty plan to a feeder, which nothing has confirmed). **Hardware-gated:** no feeder has
  confirmed a feed from here.

## 3.56.1

- **The panel showed "Use Other Hopper When Empty" as off, and the hoppers' feed amounts as empty (LPW-205).** The
  panel read these local-only settings from a state document that lacked the `local` section Home Assistant is given,
  so the switch flipped back to off on mobile, read off again once the sidebar was reopened on desktop, and never
  reflected what Home Assistant showed. The setting itself was always stored and obeyed; only the panel's reading of
  it was wrong.

## 3.56.0

- **Petlibro feeders: the plan the feeder holds is now known, so its clock can be set safely (LPW-110).** LocalPaw
  measured a feeder's clock but could never correct it: the plan stored here was only shown, never sent, so it could
  not tell which meals a jump would skip or repeat. Now **`POST /api/petlibro/plan/send {serial}`** sends the stored
  plan to the feeder (replacing the one it holds; an explicit act, never a side effect of storing), the feeder's own
  request for its plan is answered from a stored plan (with none stored, nothing changes), and the plan counts as
  *held* only once the feeder acknowledged it with code 0 (kept across restarts, cleared by any edit). The clock
  rules follow Petlibro Local's: a slow clock waits for a meal it has not yet fed, and is set anyway after an hour
  with the skipped feed logged; a fast clock is never forced back over a meal; a meal the feeder already dispensed
  (matched by plan id) no longer holds a correction; three corrections that do not take leave the feeder alone for
  an hour. **Hardware-gated:** no feeder has confirmed it accepts a plan from LocalPaw or an unasked time answer. The
  panel has no button for sending yet; use the API.

## 3.55.0

- **A notification layer, first slice (LPW-203, ADR-0019).** LocalPaw can now tell you when something needs you,
  brand-neutrally: a condition becoming active (low food, low water, filter due, cleaning overdue, desiccant, bowl or
  housing due, offline) is sent once, "due" kinds repeat at most daily, and what was active is remembered across
  restarts. Nothing is judged offline or cleared in the first two minutes after a start. Petlibro devices report
  their conditions today; PetKit follows. **Off until you give it somewhere to send:** add a webhook to
  `notifications.json` in the data directory, `{"channels": [{"type": "webhook", "name": "x", "url": "https://..."}]}`
  (a JSON POST with the device name, the condition and the time, never a credential). Optional keys:
  `notify_cleared`, `enabled_kinds`, `disabled_kinds`, `disabled_devices` (`"petlibro:<serial>"`). ntfy, Home Assistant
  and a panel settings page are the next slices.
## 3.54.2

- **A LocalPaw-only setting changed in the panel now reaches Home Assistant (LPW-204).** Settings that never go to the
  device (**Use Other Hopper When Empty**, the Feed button portions) are saved here with no device reply, and nothing
  republished the device's state, so HA kept showing the old value (the hopper switch read off after being turned on in
  the panel) until something else triggered a publish. The panel now republishes right after saving.

## 3.54.1

- **The HA feeding-schedule entity no longer shows an empty schedule for a dual-hopper feeder (LPW-202).** A D4S with six
  meals showed `{"schedule":[]}` in Home Assistant while its meals ran: 3.50.1 gave a dual hopper compact JSON (about 42
  characters a meal), six meals passed HA's 255-character cap, and the fallback cut the only group off. A **dual hopper
  now shows a line too, with both hoppers**: `09:00=1/1, 12:30=0/1` (hopper 1 / hopper 2), and takes the same on save
  (both amounts are required, since which hopper a lone number meant would be a guess). Anything that still cannot fit
  (weekday groups, a very long list) shows a note, `too long to show here - edit the schedule in the panel`, and never a
  schedule cut short or an empty one. Saving the note, or any text that is not a schedule, is refused and leaves the
  schedule alone.

## 3.54.0

- **Petlibro feeders: volume, indicator light, Buttons Lock and display (LPW-201, parity with Petlibro Local, LPW-100).**
  A **One RFID** gets **Volume** (0 to 100) and **Display** on or off, each sent as the one field. A **Granary** and the
  Granary camera feeder get **Volume**, **Indicator light** and **Buttons lock**. Their settings travel together: the
  vendor app always sent volume, `audioUrl`, `enableAudio`, `lightSwitch`, `lightAgingType` and `disableHardwareButton` as
  one message, even to change a single one, and a lone field was never seen, so LocalPaw repeats the others from what the
  feeder last reported. Until it has reported its volume, light and lock, the command is refused rather than sending a
  default in their place (a light switched on, a lock released, by a command about something else). The Polar and the
  Air feeder get none. They are settings, not actuators, so they are not special-cased like Feed Now. Graded `reported`
  (Petlibro Local's notes), hardware-gated: no feeder on this install. Entities appear only once the feeder has
  reported the setting.

## 3.53.0

- **Petlibro feeders: desiccant, bowl and housing upkeep (LPW-200, parity with Petlibro Local, LPW-100).** The One RFID,
  the Granary and the Granary camera feeder get, for each of the desiccant pack (14 days), the food bowl (7) and the
  housing (30): **days remaining**, a **due** problem sensor, a button to record it done (**Desiccant replaced**,
  **Bowl cleaned**, **Housing cleaned**) and an **interval** (1 to 365 days). Like the fountain's cleaning, it is kept in
  LocalPaw and nothing is sent to the feeder, and it stays unknown until you have pressed the button once. "Due" starts a
  few days early so there is time to get a new pack: 3 days for the desiccant and the housing, 1 for the bowl, never
  more than half the interval. The same behaviour as Petlibro Local's, on the store the fountain's upkeep already uses
  (`petlibro_maintenance.json`). The Polar and the Air feeder have none. Not here: notifications for the due alerts
  (LPW-112). Graded `reported`; hardware-gated, since this install has no feeder.

## 3.52.0

- **Dual-hopper feeders: an empty hopper's meals can come from the other one (LPW-199).** A D4S or D4SH has a new
  switch, **Use Other Hopper When Empty**, **off by default** because the two hoppers often hold different food. When it
  is on and exactly one hopper reads empty (`food1`/`food2` is 0) while the other does not, every meal's portions for
  the empty hopper are added to the other in what the device is *given* (its schedule fetch, the schedule push and a
  panel save). The schedule saved here is not touched, so refilling the hopper puts the plan back. When a hopper
  empties or is refilled, or the switch is flipped, the device is told to fetch its schedule again, since it runs the
  one it last fetched (today and tomorrow). An unknown reading never redirects, and neither does both hoppers being empty.
  **Not redirected:** the manual Feed buttons, which name a hopper on purpose. Hardware-gated: it relies on the hopper
  readings being right and on the feeder running the schedule it fetched (the D4S meal still needs confirming).

## 3.51.0

- **Proxy mode: "Keep my feeding schedule", and the cloud can no longer push a schedule over MQTT (LPW-198).** The
  3.50.2 fix (a feeder with a schedule saved here is answered by us for `dev_feed_get`) is now a switch in the proxy
  guards, **on by default**, and its MQTT half exists: a `property.set` the cloud sends carrying a `feed` is stripped for
  a device with a schedule saved here (the frame is dropped if nothing else was in it) and recorded among the refused
  attempts with the cloud's value, so you can see what the PetKit app tried to put on the feeder. Other keys in the
  same frame go through. Turning it off lets the schedule from the PetKit app through, for anyone who manages feeding
  there. A device with no schedule saved here is never affected. **Not done on purpose:** sending our schedule to the
  cloud. LocalPaw asks PetKit only when a button is pressed, no device write of a schedule has been captured, and it
  would hand PetKit your feeding times. The MQTT path is hardware-gated (D4H and D4SH are the MQTT feeders).

## 3.50.2

- **A feeder in proxy mode now runs the schedule saved here, the panel says when the device has fetched it, and a
  device is no longer left "unavailable" in HA after a restart (LPW-197).** Found on a D4S, from the owner's captures.
  (1) For a device PetKit's cloud knows, the cloud's `dev_feed_get` answer is an **empty** schedule, and proxy mode served
  that instead of ours on every poll, so a meal scheduled at 19:20 never ran (the D4 only worked because the cloud
  refuses it with 704, which falls back to our answer). A device with a feeding schedule saved here is now always
  answered by us for `dev_feed_get`, the cloud's reply still recorded; a device with none keeps whatever the cloud says.
  (2) The schedule editor's badge stayed at "Saved, waiting for the device" for good, because a schedule cannot be read
  back. A feeding schedule is polled, though, so the badge now changes to "The device fetched it at HH:MM" once the
  device has asked for it after the last save. (3) The heartbeat and state-report handlers marked a device online
  themselves, so the check that tells Home Assistant it is back, which runs after the handler, never saw the change: a
  feeder whose first contact after an add-on restart was a heartbeat stayed unavailable until it happened to hit some
  other endpoint, often minutes. They now tell HA on that edge. Graded hardware-gated: confirm a meal dispenses on the D4S.

## 3.50.1

- **The feeding-schedule entity in Home Assistant fits its 255 characters, and saving from HA no longer erases queued
  feeds (LPW-192, from upstream petkit-local PRs #69 and #77).** HA caps a text entity at 255 characters and, past that,
  shows "unknown" and logs a warning on every publish; the stored schedule carries each group twice (`it` and its
  `itemJsonString`) plus bookkeeping, so a handful of meals already overflowed it. A **D4** (and the other single-hopper
  feeders that store portions) now shows `07:00=1, 18:30=2` (`none` when empty) and takes the same on save; a bare
  `07:00` is one portion. Other feeders (dual-hopper, D4H) get a compact JSON of just `re` and `it`, cut to whole
  groups if it would still overflow. A save from HA is **merged over what is stored**, so `deferred` (queued one-off
  feeds) and the rest of what the view hides survive it; before, any save from HA replaced the whole schedule. A blank or
  malformed compact save, or non-JSON on a model that takes JSON, is refused and leaves the schedule alone. A save from
  the panel now refreshes the HA entity. The entity's key and value path are unchanged.

## 3.50.0

- **Petlibro feeders: food, door, battery and power source, and how the last feed went (LPW-196, parity with Petlibro
  Local, LPW-100).** A feeder now reports **Low food** (from `surplusGrain`; the hopper sensor is not always reliable),
  **Door open**, **Battery** (`electricQuantity`, 0 to 100) and, on the two models where Petlibro Local confirmed the
  field (PLAF301 and PLAF103), **On battery** and **On AC power** from `powerType`. That field is only trusted when the
  device pushes it by itself, never from the reply to our own `ATTR_GET_SERVICE`, where it is not the same thing. Each
  entity appears only for a feeder that reported the reading. **Last feed result** now reads `OK`, `Short`, `Failed` or
  `Busy` (error 2002) instead of `completed` / `not completed`, and the expected and the error code are kept alongside
  it; an automation matching the old strings needs updating. Graded `reported` (from Petlibro Local's notes), no feeder
  on this install, so it stays hardware-gated. Not in this slice: volume, light and buttons-lock writes, upkeep,
  plans in HA, the Polar and the Luma.

## 3.49.0

- **Petlibro: the 2.5 L Dockstream (PLWF105, serial `WF01...`) is told apart from the Dockstream 2 (LPW-195, parity with
  Petlibro Local, LPW-100).** A `WF01` unit has been seen on the wire under both model codes, `PLWF106` and `PLWF105`, and
  until now only the first was let through: a unit that spoke as PLWF105 was refused by the broker's topic check, its
  messages were dropped and the commands meant for it were never subscribed to. A serial prefix can now list the other
  codes it also speaks (just `WF01`, and only that one), and a device is subscribed to each. A topic is still limited to the
  device's own serial, and no other prefix can borrow a code. Three things differ for a 2.5 L Dockstream, all from Petlibro
  Local's owner reports: it has **no pump control**, so it gets no Pump switch and a pump command is refused; its scale
  reads the container with the water (about 599 g empty), so **Low water** takes 600 g off the scale before comparing
  with the level the device sends (500, which can only be water), since compared as it is the alert could never go off;
  and the card names it "Dockstream (2.5 L)". The Dockstream 2's own check is unchanged. Graded `reported`, and nothing
  here has been tried on a real one: nobody on this install owns a `WF01`.

## 3.48.0

- **Petlibro fountains: the light schedule can be set (LPW-116, parity with Petlibro Local, LPW-100).** What had
  blocked it was the time format, and Petlibro Local recorded it from a proxy capture of the vendor app: the window is
  sent as local `HH:MM` strings **and their UTC twins**, with the window's length in minutes (wrapping past midnight)
  and a flag, 1 for the light as set and 2 for the light on a schedule. The flag alone does nothing, so switching the
  schedule off resends the times with 1. Home Assistant gets a **Light schedule** switch, which replaces the read-only
  "Light on a schedule" binary sensor (its retained entry is cleared once, like the pump and light in 3.11.0), and **Light
  on time** and **Light off time** as text entities (`HH:MM`, 24-hour, since Home Assistant's MQTT integration has no
  time entity). Changing a time resends the whole window and keeps the schedule's own on/off flag, so setting times never
  switches the schedule on. Until the fountain says whether its light is on a schedule nothing is sent, because
  guessing could turn it on. The UTC twin uses the zone's offset at that moment; the device does no daylight-saving of
  its own, so a schedule set before a clock change needs setting again (nothing re-sends it yet). The times show the
  window the fountain reported, or the app's 08:00 to 20:00 until it does. Graded `reported`: one capture, a Dockstream
  2; not yet tried on a Cordless.

## 3.47.0

- **Petlibro fountains: filter and cleaning upkeep in Home Assistant (LPW-102, parity with Petlibro Local, LPW-100).**
  Written against Petlibro Local's behaviour (MIT, release v2026.12.x), with the same rules. **Filter days
  remaining** and **Filter due soon** (three days or fewer) count to the date the fountain itself reports, rounded up
  and never below zero. **Reset filter** writes now plus the filter's life to that date on the fountain, and keeps
  the date here too, because some firmware never reports it back. **Filter life** (default 30 days, 1 to 365) is
  a setting. Cleaning is LocalPaw's own knowledge, since the device has no cleaning date: **Mark cleaned** records
  now and sends nothing, **Cleaning interval** (default 30 days, 1 to 365) sets how long it lasts, and **Cleaning days
  remaining** and **Cleaning overdue** appear once a cleaning is recorded, because before that it is unknown, not fine.
  The buttons and the two settings appear for a fountain as soon as it has reported anything. They are kept in
  `petlibro_maintenance.json` in the data directory. Graded `reported`: the filter date write is Petlibro Local's,
  seen on a Dockstream 2, and not yet tried on a Cordless. Not here: alerts and notifications (LPW-112) and the
  panel's own controls for these, which follow.

## 3.46.0

- **Petlibro fountains: drinks are detected, and Home Assistant gets Water today, Water yesterday, Drinks today,
  Last drink and Last drink amount (LPW-194, parity with Petlibro Local, LPW-100).** A fountain sends its scale
  (and, on the cordless one, its radar) in a burst of water readings, and a drink is what the weight does around
  them. This uses **Petlibro Local's own drink detection, adapted from its `water_cap.py` (MIT, release v2026.12.5)**,
  with its constants unchanged because they were tuned on real captures of the Dockstream 2, the Cordless and the RFID
  fountain: the plain Dockstream 2 counts a drop between two settled weights, the Cordless waits for the radar to
  stay quiet for 45 seconds and the weight to stop falling so the flickers of one drink join up, and the RFID
  fountain ends a drink when its tag has gone and the weight is steady. A paw on the plate, a reservoir lifted off
  and a refill are not drinks, and a drink under 5 g, or one that repeats the last inside 15 seconds, is dropped
  as noise. Drinks are kept for 60 days in `petlibro_drinks.json` in the data directory, and the figures roll over
  at **local midnight**, not UTC. A gram on the scale is read as a millilitre. They are graded `reported`: it is
  their reading of captures, not something the firmware states, and nothing here has been checked on another
  fountain. Not in this release: which pet drank (RFID attribution, LPW-111) and drinks in the shared history
  (LPW-159, until their meaning is confirmed on a device).

## 3.45.0

- **Petlibro Dockstream 2 Cordless: Charging, On AC power and Pet detected (LPW-193, parity with Petlibro Local,
  LPW-100).** The cordless fountain reports a `batteryState` (CHARGING, CHARGED or DISCHARGING) and a radar flag in
  every water report. They are now three binary sensors in Home Assistant, and only for a device that sent them,
  so the wired Dockstream 2 gets none. **Charging** is on while it charges. **On AC power** is on while the
  charger is connected (charging or charged), read from `batteryState` because that is the only mains signal this
  model sends. **Pet detected** is on when any sample in the latest report, about 45 seconds of them, saw something
  in front of the fountain: the radar flickers while a pet drinks, so the newest sample alone would mostly say no.
  Graded `reported`: Petlibro Local saw `batteryState` and the radar on one cordless fountain (firmware 0.3.61),
  and nothing here has been checked on another. A word `batteryState` has not been seen with is ignored.

## 3.44.1

- **D4: the signup reply carries the settings block the cloud sends, and scheduled meals go out in the D4's own
  format (LPW-191).** A real D4 (firmware 1.267) was captured through the real cloud by an upstream contributor
  (alex-so-3/petkit-local#68): its signup reply holds a seven-key `settings` block (`foodWarn`, `foodWarnRange`,
  `manualLock`, `lightMode`, `lightRange`, `factor` 10, `feedSound`), and a reply without it, or with only part
  of it, left meals undispensed or made the D4 restart about every two minutes (ours re-signed up about every 147
  seconds). The D4 now gets the full block, keeping any value you stored and adding or dropping no other key, and
  `dev_device_info` carries `factor` too. The feeding schedule it fetches has one `a` per meal in tenths of a
  portion (a stored 1 portion is sent as `a: 10`) and `latest` holds at most the next five feeds in time order;
  serving more reboot-looped it. What is stored, and what the editor shows, is still portions. Nothing changes
  for any other model, the D4H included. Fixture-tested from that capture; not yet checked on the 1.255 D4 here,
  so LPW-191 stays open until a scheduled meal dispenses.

## 3.44.0

- **Preferences: how LocalPaw shows units and times (LPW-155, ADR-0017; design review LPW-176).** The Settings
  page has a new **Preferences** section with a **Display** card: **Measurement system** (Automatic, Metric or
  Imperial), **Time format** (Automatic, 12-hour or 24-hour) and **Language** (Automatic or English, the only one
  there is for now), with a live preview. "Automatic" is worked out from your browser. The choice is stored in
  `preferences.json` in the data directory (new `GET`/`PUT /api/preferences`; a value outside the allowed set is
  refused). It only changes what the panel shows: imperial turns grams into ounces, kilograms into pounds, ml
  into fluid ounces and °C into °F on entity values, a pet's weight and the Timeline's weigh-ins, and the time
  format applies to every time the panel writes (the Timeline's time column resizes with it). Nothing is sent to
  a device, and no entity key, unique id or value published to Home Assistant changes. The pet weight field
  still takes kilograms. Portion calibration for feeders is the next release.

## 3.43.0

- **The Settings page's Patchers and Bluetooth set-up follow the design (LPW-189, design review LPW-176).**
  **Patchers** opens with the red "Risk" banner (an interrupted patch can leave a device unusable; everything
  is written to the writable /system partition and removing a patch reboots back to stock), then one card per
  device in a grid, each holding its patchers with their Applied badge, description, the space it needs, the
  public-key field where one is needed, **Run patcher** (red) and Remove. Running or removing a patch now asks
  in the panel's own dialog, with a red button, instead of the browser's. **Bluetooth set-up** is a card that
  explains the method and has a **Start Bluetooth set-up** button, which opens the Add device wizard already on
  PetKit's Bluetooth method (on a browser that cannot do Web Bluetooth it opens on the choice, where the reason
  is shown). The old inline form is still there, in a folded card named "Provide from this page", so nothing
  that worked is lost. Preferences is the last section still to come.

## 3.42.0

- **The Settings page's Cloud proxy follows the design (LPW-189, design review LPW-176).** A switch at the top
  chooses **PetKit** or **Petlibro** (it only appears when Petlibro is on), and each brand's cards are built from
  the same rows and cards. **PetKit** has a Mode row (Block cloud, recommended, or Forward to PetKit), the upstream
  server and DNS rows when forwarding, a **Guards** card with one row and switch for each of the six guards, and a
  **Blocked attempts** card that now always shows and says "Nothing blocked so far" when it is empty.
  **Petlibro** has the experimental banner, the three modes as tiles (Off, Observe, Relay), the cloud server and
  port, and cards for Current sessions, Blocked rules and What the cloud said. Switching Petlibro's mode now asks
  in the panel's own dialog, and Relay's button is red; turning on PetKit forwarding asks too, which it did not
  before. Nothing was removed: every option, field and table is still there. Next in this redesign are Patchers,
  Bluetooth set-up and Preferences.

## 3.41.0

- **The Settings page follows the design, first part: its frame, Connection, Storage and Diagnostics (LPW-189,
  design review LPW-176).** The page opens with the design's header (SETTINGS, **LocalPaw**, and a line saying a
  device's own settings are in its drawer) and a menu with an icon per section; on a phone the menu is a row you
  scroll sideways. Every section is a stack of cards that **fold from their chevron**, with the drawer's
  spacing, and a setting is a row: its name and one sentence on the left, its control on the right.
  **Connection** is "Addresses devices must use" (the API address, the ports a device dials and what each is
  for, the broker certificate, the sign-in check), "Home Assistant" and "About this install" (the version).
  **Storage** gains a **Storage health** card (disk used and free, media and database size, the oldest media),
  and the retention caps are a table plus a History card of day counts; every category and field is still
  there. **Diagnostics** is "Capture mode" (the switch, the sensitivity warning and a Recording/Off status) and
  "Capture files" (each file with its lines and size, Download and Delete, and the viewer). Turning capture on,
  and deleting a capture file, now ask in a dialog of the panel's own instead of the browser's. New read-only
  `GET /api/storage` feeds the health card. Cloud proxy, Patchers, Bluetooth set-up and the new Preferences
  page follow in the next releases.

## 3.40.0

- **The Activity page's History tab follows the design (LPW-188, design review LPW-176).** The page is the
  concept's stack of blocks. The first holds the filters on one row, **Show** (Events or Readings), **Type**,
  **From**, **To** and **Group by**, and they apply as you change them, so there is no "Show history" button.
  The device filter is the **picker at the top right of the page**, which now stays visible on History
  (it lists the Petlibro devices with kept history too), and a line under the filters says which device it
  is on. Then comes the blue **Coverage is unknown** banner, a **Summary** block (periods are named "Today,
  Fri 11 Dec", "Wed 9 Dec" or "Dec 2026"), an **Events** or **Readings** block with how many results it has
  and a Download button, and **Feeding history**, whose Feeder and Group by are in its header and whose
  rows carry a bar for the portions. The tables are one rounded frame with a sticky header and **load more as
  you scroll** (ten rows show, the next 50 come when you reach the end), so Previous and Next are gone;
  Download saves what is loaded. A provenance of "Receipt time" shows as an amber badge, and a time is
  `12-21 14:48`, with the full date and seconds on hover. Feeding history now uses the same From and To as the
  rest of the page instead of its own. The dropdowns follow the concept too: **Type** is a picker with "All
  types" and the types that exist for the chosen device and dates (a new `GET /api/history/{events|readings}/types`
  answers it; the history query itself is unchanged), **Device logs** picks a device instead of a file (a
  second "Log file" picker shows only when a device has uploaded more than one), and every device picker
  lists names only, with "#id" added just when two devices share a name. The Download icon says "Export as
  received (JSON)".

## 3.39.0

- **The Activity page's Logs tab follows the design (LPW-187, design review LPW-176).** The three parts are
  now the concept's blocks, with the same spacing and type as the rest of the panel: **Persistent service
  diagnostics** folds from its chevron, **Live traffic** has its title and a line saying what it shows, and
  **Device logs** has labelled fields. Live traffic gets the concept's toolbar: **Pause** (the traffic keeps
  being collected and the list catches up on **Resume**), **Hide heartbeats**, **Autoscroll**, how many
  messages there are, **Download** and a quiet **Clear**. A device picker in the same toolbar shows one
  device's traffic only; it is the same filter as the one at the top of the page, so choosing in either
  changes both and the Timeline. A row reads as the concept's console: the time (24-hour), the device's
  name, the protocol and the message, in three colours on a dark panel. A row still **opens to show the whole
  request** (headers, body, what was proxied) and still has its Copy button, which the design does not draw.
  A row you opened stays open across a Resume. On a phone the message wraps instead of being cut off.
  Nothing changes in what is collected or how.

## 3.38.0

- **The Activity page's Timeline follows the design (LPW-185, design review LPW-176).** The page now opens
  with the eyebrow, "What *happened*" (the last word in italic blue, like "home" on Devices) and a line
  saying what the page is for, then the three views (Timeline, Logs, History) as tabs on a hairline with the
  device picker at its right end. Under them the date bar has previous and next day buttons around a date
  field, the day ("Today, Sun, Dec 13") in bold and how many events it holds, and, on the right, a search box
  and a **Filters** menu. The menu is multi-select and lists **Kind**, **Pet** and **Device** with a
  **Clear all**; what is applied shows as removable chips under the bar, with a Clear all of their own, and
  the button carries how many. The Device section is left out when a device is already chosen at the top or
  when the Timeline is inside a device's drawer. The whole day is **one card** with a grey line down it, the
  time to its left and a hollow dot per activity: blue normally, **amber** for a health alert (a yowling
  visit) and **red** for an error the device reported. Each activity is a bold title ("Black used the litter
  box", "Feeding completed"), one muted line with its type, device, how long it took, the weight and who it
  was, then its photos and clips, any steps under it, and a **Debug** fold that opens the raw payload the
  device sent, with how LocalPaw read it folded below. The first 10 activities show, then **Show N more**.
  Searching covers the whole day, not only what is on screen, and no longer asks the server again. The
  Timeline tab in a device's drawer is the same view filtered to that device and changed with it. The hour
  scale at the right, the "Today" button and the old Debug-info switch are gone. The timeline API takes a
  comma-separated list for `filter`, `pet` and `device` (one value works as before) and returns each
  activity's `severity` and the day's `total`. Not done here: Logs and History keep their current look and
  are the next passes, and the design's "received" note (for an event whose own clock is unknown) needs the
  timeline to say which times are receipt times, which it does not yet.

## 3.37.0

- **The Pets page and the pet drawer follow the design (LPW-182, design review LPW-176).** The page opens with
  the eyebrow and "Who lives *here*" (the last word in italic blue, like "home" on Devices) and an **Add pet**
  button; the placeholder "Add a pet" card stays after the pets. Each pet is a card with its photo (or first
  letter) beside the name, kind and breed, its **last weight** and **age** under that, and a line naming **the
  last device it used** and when, which is new in the pets list (`last_visit`). The drawer is the device
  drawer's frame with four tabs. **Profile** has the photo, the fields, the spayed or neutered switch and notes,
  the Weight history card (still the design's "Planned" sample, not real readings), and **Delete pet** and
  **Save changes** at the foot. **Links** keeps what works today, PetKit identity (link and unlink) and Other
  services (recorded links, with Petlibro, Tuya and others marked coming soon). **Recognition photos** is
  there when a camera device recognises pets and disabled, with the reason on hover, when none does.
  **Unrecognised** lists the PetKit pets no profile matches, with a count on the tab, and attaches one to a
  pet; the same list no longer repeats on the page. Every card in the drawer folds. Spayed or neutered is a
  switch now, so a pet whose value was never set shows as off. Reassigning one recorded visit to another pet,
  and a real weight chart, need new backend work and are filed as LPW-183 and LPW-184.

## 3.36.0

- **A Bluetooth accessory's drawer and a Petlibro device's drawer are the same drawer as every other
  device's (LPW-180, design review LPW-176).** They had been built separately from the old cards; a card now
  looks and behaves the same whatever the device or its connection, and only what is in it changes. Every
  block folds from its chevron, **Actions** is the first block and sticks to the top once it scrolls away, and
  the tabs hold the same blocks under the same names: **State** as tiles, **Identity**, **Controls** as setting
  rows (the name and what it does on the left, the switch, select or number on the right, and the receipt of
  the last write under it), and an **Advanced** tab with the same warning and a **Danger zone** in the error
  colour. A **Bluetooth accessory** has Actions (Read now and its own buttons, greyed with the reason in a note
  when its parent cannot pass commands on), State, Connection and Identity, Controls under Settings, and Unpair
  in the Danger zone. A **Petlibro** fountain's pump and light are two switches in Controls under Settings,
  with the same receipts as every other write; a
  feeder has Feed now and its portions in Actions; both have State, Identity and History, and Forget this
  device in the Danger zone.

## 3.35.1

- **On a phone the top bar is shorter and no longer has the Add device button (LPW-181, design review
  LPW-176).** The bar was 56px with 44px buttons in it, under Home Assistant's own header, and read as heavy; it
  is 48px now, with the logo, the connection dot and the light/dark button. Add device is not in the bar at 680px
  and below, because the Devices page ends with an "Add a device" card (and shows one when there are no
  devices). The "Group by" label and its choice sit on one line at every width. Wider screens are otherwise
  unchanged.

## 3.35.0

- **The device drawer's Advanced tab follows the design (LPW-180, design review LPW-176).** It opens with a
  warning that these tools talk to the device directly, then folding blocks in the design's order: **MQTT
  product key** (in a box, with Copy and Save), **Debug logging** (a row with its switch), the **raw schedule
  JSON** (moved here from Settings in 3.34.0), **Diagnostics** (the last HTTP report, the last MQTT post and
  the connection), **Not shown above** (a table, only when the panel has entities it has no card for), **Raw
  command** (a Command JSON field, Send, and the examples) and a **Danger zone** in the error colour holding
  Remove device. Those were separate cards and disclosures before. The design's "Clear data for this device" is
  not offered, because nothing here deletes one device's history; removing a device still keeps its events and
  media, as it said before.

## 3.34.0

- **The device drawer's Settings tab follows the design (LPW-180, design review LPW-176).** Every card is now a
  block that folds from its chevron, with the same spacing as the Overview. **Controls** is a list: each setting
  has its name and a line saying what it does on the left and its switch, choice or number on the right (a
  number's Set button appears only once it differs from the device's, so a click on the arrows is never a
  write), and under the control a line says where the last write stands: waiting for the device to ask for it,
  sent, the device replied, or **confirmed by its report**. That line follows the command's receipt and says
  only what the receipt does; a write over MQTT stays at "Sent" because the broker reports nothing. The
  **Feeding schedule** is the weekdays on top and one row per meal (time, portions with − and + for each hopper,
  a bin), with **Add meal** and **Add days** in a footer that also holds the status (*Unsaved changes*, then
  *Saved, waiting for the device* or *Sent to the device*), **Discard** and **Save to device**. Save used to
  appear only after an edit and the raw JSON sat in the same card; the JSON is now under Advanced. The other
  schedules get the same footer. **Timezone**, **Sounds**, **Deferred feeds** and **Bluetooth accessories** are
  rows and lists in the same layout: a deferred feed can be cancelled from its row, and each paired accessory
  has a button that opens its drawer. The Settings cards follow the design's order. The card that was called BLE
  accessories is now Bluetooth accessories.

## 3.33.0

- **The device drawer's frame and its Overview tab follow the design (LPW-180, design review LPW-176).** This
  covers the PetKit Overview and what every drawer shares; the Petlibro and Bluetooth accessory Overviews and the
  other tabs are reviewed next. The tab now opens on **Actions**, then **State**, then the camera block when
  there is one, then **Identity**, and every block folds from the chevron in its header (what you folded stays
  folded when the page refreshes). Actions are grouped by what they do (Cleaning, Feeding, Pump, Cycle,
  Maintenance, Consumables, Device), each group under a small label and each button with an icon, with a
  sentence under the title saying whether the device is on MQTT or waits for its next heartbeat. When the Actions
  block has scrolled out of view, a bar with its first two actions and a menu for the rest stays at the top of the
  drawer. State is a grid of small tiles, one reading each (its name, the value large, and where it came from),
  with a reading nobody has reported shown as Unknown rather than a dash; the table with each value's path in
  the state is now behind "All entities" and replaces the "Show every entity" switch, next to "Raw JSON".
  Identity is a list of rows (serial, MAC, firmware, last heartbeat and telemetry, queued commands, HTTP and
  MQTT messages counted apart, product key, device name). The frame has 24px between the drawer's edge and its
  blocks and between blocks, no line between the header and the tabs, a close button without a border, and the
  device's photo in the header when there is one (the icon when there is not). The Actions sentence says that
  actions which cannot be undone ask before they run, because those are the only ones that do; the concept's
  wording promised it for every physical action.

## 3.32.2

- **The top bar and the Devices page header match the design (LPW-179, design review LPW-176).** The tabs fill the
  bar, so the selected one's underline sits on its bottom edge, and their text and icons are larger (16px and
  18px). The bar is 60px tall, and its content lines up with the page in the same centred column. The right side
  now runs connection state, then Add device, then the light/dark button. The state is a dot and a word,
  "Connected" or "Reconnecting", with no border. The light/dark button has no border and shows a sun in dark and a
  moon in light. The page starts 32px below the bar, and "home" in "Your pets’ home" is set in italic serif, in
  blue. The logo is LocalPaw's own blue house with the paw again: the panel's copy had been orange since 3.27.0. It
  is also the favicon and the sign-in page's logo. The "LocalPaw" wordmark now shows inside Home Assistant as well.
  Between 681 and 960px the state and Add device keep only their dot and plus, so the bar fits on one row.

## 3.32.1

- **Live updates no longer redraw the Devices page or reset the open drawer to Overview (LPW-177).** Every device
  message, and the keep-alive every 25 s, refreshes the page. The selected drawer tab was one value shared by every
  drawer, and each refresh also repainted the hidden Petlibro panels, so the open drawer jumped back to Overview
  every few seconds. Each drawer now keeps its own tab, only the open drawer is repainted, and a drawer that is
  closed opens again on Overview. The card grid was rebuilt whenever any card's data changed, and a card's "last
  heard" changes with every message, so every product photo reloaded and a hover, a focused button or an open menu
  was lost. Now only the cards that changed are updated in place, never their photo, and a card you are using (focus
  inside it, or its menu open) is updated once you leave it. An accessory drawer is no longer repainted while you are
  typing in it, and the loading placeholders are shown only for the first load.

## 3.32.0

- **The device drawer says when the device is offline (LPW-173, follow-up of LPW-171).** The cards grey out their
  actions when LocalPaw has not heard from a device; the drawer's Actions block and Controls card (a PetKit device or a Bluetooth
  accessory) now shows the same sentence above its buttons, and adds that you can still send from there. The buttons
  stay live on purpose: the offline watchdog can be wrong, and the drawer is where you try anyway.

## 3.31.0

- **The stylesheet is tidied (LPW-172, follow-up of LPW-163).** `styles.css` had 20 selectors defined twice (a second
  copy of the base block, the header, the notices, the links and the schedule chips, left over from the redesign
  stages). Each pair is now one rule with the values that were actually winning, and the explanations that went with
  them were kept. Checked by comparing the computed style of every visible element in 64 page states (every tab, the
  drawers, the wizard, light and dark, 1280 and 390 px) before and after: no real difference. Nothing changes on
  screen.

## 3.30.0

- **A greyed-out action now says why (LPW-171, follow-up of LPW-163).** The cards API (`/api/cards`) sends
  `disabled_reason` with every action: empty when it can run, a sentence when it cannot. A device card whose device is
  offline (or whose Bluetooth accessory's relay is offline) greys out its actions and shows the sentence under them,
  in words and an icon, not only colour. Before, those buttons stayed live and a feed or clean sent to an offline device
  was queued and then dropped. Petlibro already explained itself in the drawer and is unchanged. The device drawer's own
  action buttons are not greyed out by this release.

## 3.29.0

- **Inside the device drawer, second slice (LPW-170).** The schedule editors use the same radii, hairlines and quiet link
  buttons as the rest of the drawer, their weekday chips and time fields are tinted from the panel's tokens, and they no
  longer push the drawer sideways on a phone (the editor's minimum width was 420 px). Notices ("Readings only through
  this device", "The scan type is a guess", "Cannot be controlled right now") are one tinted block with a bar on the
  left, from the status colours, in light and dark. An accessory's facts strip (address, relayed by, serial, last
  reading) is a block like the others. Not yet checked with a real device: the camera and AI blocks, which a device
  without them never shows. No control, setting or entity moved.

## 3.28.0

- **Inside the device drawer, first slice (LPW-170, follow-up of LPW-163).** The State table now reads name, then value on
  the right, with the raw key as a quiet second line under the name instead of a third column. A switch that is on uses
  the panel's accent colour rather than green, and has a visible focus ring. Collapsible blocks (Diagnostics, Remove
  device, raw command, Raw state) get a chevron that turns when open. The schedule editors, camera and AI blocks and the
  Bluetooth accessory drawer are still in their older style and stay on LPW-170. No control, setting or entity moved.

## 3.27.0

- **Phones, keyboards, sign-in (LPW-168, stage 6 of LPW-163).** On a phone every button, field, menu and tab is at least
  44 px tall, the small "?" help buttons have a larger touch area, and nothing scrolls sideways at 360 px (wide tables
  scroll inside themselves). Every control shows the same visible focus ring when reached with the keyboard, and a
  reduced-motion setting now removes all animation. The sign-in page uses the panel's card, type, colours and button,
  with a real label for the token field. Inside Home Assistant's frame the panel's own header is slimmer. The header, sign-in page and tab icon keep LocalPaw's own
  logo, now orange in light and dark (it only looked orange by accident of a colour filter before). A new test
  checks that the colour pairs meet WCAG AA contrast, in light and dark. No control, setting or entity moved.

## 3.26.0

- **Activity, Pets and Add device finish the new look (LPW-167, stages 4-5 of LPW-163).** The Activity views (Timeline,
  Logs, History) and the Add device wizard's "how to add it" choice are now real tabs, underlined, and they move with the
  arrow keys, Home and End; focus follows the selected tab. The "+" in the Pets page and the mugshot tile are icons like
  the rest of the panel. Settings keeps its left menu from 3.23.0. No Preferences page yet: units, clock and language
  are LPW-155, and the design does not add a page before it has something to hold. Only the look and the keyboard
  behaviour change; no control, setting or entity moved.

## 3.25.0

- **The device drawer, redesigned (LPW-166, stage 3 of LPW-163).** One drawer for every device, whoever made it: a header
  with the category icon, name, model, state, how it connects and when it was last heard; real tabs (Overview, Settings,
  Advanced, Timeline, only the ones with something in them) that move with the arrow keys, Home and End; blocks of one
  concept each. A Petlibro device now uses the same drawer and tabs as a PetKit one (Overview with its controls, Feed now,
  readings and history; Advanced with its details and Forget), instead of a layout of its own. Opening slides in over
  360 ms and closing is quicker, focus goes to the close button, stays inside the drawer, and returns to the card; Escape
  and the scrim close it, and a reduced-motion setting removes the slide. Command receipts read Sent, The device
  acknowledged it, Confirmed by its report, or Failed, with an icon, and are announced by screen readers. Only the look
  and the keyboard behaviour change; no control, setting or entity moved.

## 3.24.0

- **The Devices page, redesigned (LPW-165, stage 2 of LPW-163).** Every device card has the same layout whoever made it:
  a picture or category icon, one state badge, one connection chip (Wi-Fi, MQTT, Bluetooth or offline), the name and
  model, the most urgent alert first, two facts, how it reaches LocalPaw and when it was last heard, then one main
  action with the rest under a "more" menu (arrow keys, Escape, focus returns). A Petlibro device is the same card with
  an Experimental badge. New: a "Group by" choice (nothing, or type), loading placeholders, and an error banner with a
  Try again button. Offline and attention states differ by shape and word as well as colour. Only the page changed;
  no action, setting or entity moved.

## 3.23.0

- **A new look for the panel, first stage (LPW-164, story LPW-163, ADR-0018).** The panel now takes its colours from
  Home Assistant's theme variables and falls back to its own values when it runs outside Home Assistant, in a light and
  an independently chosen dark set. The four main pages are real tabs with an underline on the active one (a bottom bar
  on a phone), Settings has a left menu, and every emoji in the panel is replaced by a Material Design Icon, bundled
  with the panel so it works offline. Corners are smaller, buttons are no longer pills, and the page title lost its
  italic word. Only the look changes: no setting, entity, API or behaviour moved. Later stages redo the Devices page,
  the device drawer, Settings, Activity and Pets, and the phone layout; until then those screens carry the new colours
  and tabs but their old layout. Icons are from Pictogrammers' Material Design Icons (Apache-2.0).

## 3.22.1

- **Fixed: forgetting a Petlibro device left its entities in Home Assistant (LPW-161).** "Forget this device" removed
  it from LocalPaw but not from Home Assistant, whose entities stayed with their last values because the retained MQTT
  topics were never cleared. Forgetting now publishes an empty retained payload to each of the device's discovery
  topics (every entity its model can have, so it also works after a restart, plus the retired 3.10.0 binary sensors),
  its state and its availability. If Home Assistant's broker is not connected at that moment nothing is removed and the
  log says so; delete the device in Home Assistant then. Also: with `petlibro_enabled` off, devices enrolled earlier are
  now published as `offline` at start, so Home Assistant shows them unavailable instead of frozen at their last value.
  Their entities stay until the device is forgotten. Fixture-tested; not run against a real Home Assistant.

## 3.22.0

- **Petlibro history in the panel (LPW-16, second slice).** A Petlibro device's drawer has a History section: its last
  twenty kept readings (water in grams, battery in percent), newest first, read from the same history API the PetKit
  devices use and refreshed at most once a minute. The Device history page's dropdown lists Petlibro devices that have
  kept readings, under their local history id, so the Readings view can be filtered to one. Nothing changes for PetKit
  devices. Events are still not recorded. The JS is checked by string tests only, not run in a browser here.

## 3.21.0

- **Petlibro readings in the shared history (LPW-16, first slice).** A Dockstream's water weight (`water.level`, grams)
  and a cordless fountain's battery (`device.battery`, percent) are now sampled into the same history the PetKit
  devices use, filed under `manufacturer="petlibro"` and the serial, so the history API (`/api/history/readings`),
  and the shared-history retention cap cover them (the panel timeline for a Petlibro device is still to do). Only values **the report just parsed carried** are sampled (never the
  merged, possibly stale state), a repeat of the same value within a day adds nothing, and a state such as pump or
  light is not a reading. A Petlibro device has no numeric id, so one is issued **once per serial**, kept in
  `petlibro_history_ids.json` and never released (forgetting a device and enrolling it again continues its history); the
  range starts at 2,000,000,000, far above any PetKit id, and the panel card carries it as `petlibro.history_id`. A
  history failure is logged and never reaches the device. **Events are not recorded yet** (a feeder's dispense, an RFID
  fountain's drinking): their meaning is only `reported`, and nothing turns that into a count. No PetKit id, topic or
  table changes. Fixture-tested; hardware-unverified.

## 3.20.0

- **Petlibro proxy mode, relay (LPW-13, second slice).** The Cloud proxy card's switch is now a mode: off, observe or
  relay (each of the last two asks before it turns on). In relay mode a **short allowlist** of what Petlibro's cloud
  says reaches a **fountain**: pump, light and flow-mode writes (`waterStopSwitch`, `lightSwitch`, `useWaterType`,
  `useWaterDuration`, `useWaterInterval`, each value range-checked) and the state request, so the Petlibro app can act
  on a fountain while the fountain itself stays off the internet. What the device receives is **rebuilt from the
  allowlisted keys, never the cloud's own bytes**, so nothing can ride along. **A feeder never receives anything from
  the cloud**, because every feeder command dispenses or schedules dispensing; the same goes for the light schedule,
  the filter, the `ota` channel and any command not named above. A message with an address, a credential or firmware in
  it is not delivered, the same message id is never delivered twice, and no more than 12 reach a device in a minute.
  The local service still answers the device's time requests and acknowledgements itself, so a slow or dead upstream
  changes nothing for the device. Every cloud message is listed with whether it was delivered and why not. Refusals for
  a feeder or an unknown command are written to disk as blocked rules; the rest stay in memory. Fixture-tested against
  a fake cloud only, and **unverified against Petlibro's real servers and a real fountain.**

## 3.19.0

- **Petlibro proxy mode, observe only (LPW-13, first slice).** In the panel API (`GET`/`PUT /api/petlibro/proxy`; there
  is no add-on option and no flag, on purpose) LocalPaw can be told to observe. For each enrolled device it then opens
  its own connection to Petlibro's real broker, signing in as the device with the credentials it learned from it, and
  **mirrors the device's messages to the cloud**. The cloud's answers are **recorded and screened, never delivered**:
  LocalPaw's own service keeps answering the device, so nothing about the device changes. The point is evidence: what
  the real cloud sends, so the gaps in `docs/protocols/petlibro.md` can be closed from captures instead of guesses.
  Screening is by content, not topic: the `ota` channel, any field named for an address, a credential or firmware, and
  any value that looks like an address are named as blocked rules, and only those rules are written to disk. An
  upstream that is unreachable or refuses changes nothing for the device, and a name that resolves to a private
  address (for example a DNS rule pointing the real name at LocalPaw) is refused, not looped. **Off by default.
  Relay, which would deliver anything to the device, is not built, and the setting refuses it.** Fixture-tested
  against a fake cloud only; nothing has contacted Petlibro's real servers, and turning it on will send your device's
  telemetry there. **Settings, Cloud proxy** now has a Petlibro card (only when Petlibro is on) with the switch, which
  asks first because it sends the device's messages to Petlibro, the server address, each session's state, the blocked
  rules, and what the cloud has said, marked clean or would-be-blocked. Cloud text is escaped, never injected.

## 3.18.2

- **A device that opens with MQTT 5.0 is refused at once, not after ten seconds (LPW-149).** T6 firmware 951 sends a v5
  CONNECT. The broker speaks only 3.1.1 and answered with a 3.1.1 refusal, which a v5 client cannot parse, so the device
  waited out its own connect timeout (10.2 s measured on a real T6 upstream, against 0.7 s for PetKit's cloud) before
  falling back, and its commands queued for the HTTP heartbeat meanwhile. The refusal is now sent in v5 shape (reason
  `0x84`, Unsupported Protocol Version). MQTT 5 is still not spoken and every other CONNACK is unchanged. Ported from
  upstream PR #41 (alex-so-3/petkit-local); fixture-tested, hardware-unverified here (no T6).
- Internal: `device_is_stale` moved to `devices/liveness.py`, and an automated test now boots the whole add-on with
  `--no-ha --no-mqtt` and delivers a command to a device, so running without Home Assistant stays supported.

## 3.18.1

- **LocalPaw no longer listens on a Bluetooth proxy unless you say the proxy is its own (LPW-142).** An ESPHome
  proxy answers exactly **one** client, the one that last asked it to listen for advertisements, and when a new
  client asks it replaces the old and the proxy **drops every Bluetooth connection it holds**. Home Assistant is
  that client on every proxy it uses, so LocalPaw's listening (on the first connection to an accessory after a
  restart, and in the wizard's Scan) took the proxy from Home Assistant, cut Home Assistant's own Bluetooth
  connections, and left it with nothing to hear. New option **`ble_proxy_listen`**, off by default: off, LocalPaw
  connects without listening (trying both address types) and the wizard's Scan says it cannot scan and to add
  the accessory by its address; on, behaviour is as before, for a proxy only LocalPaw uses. **Heads-up:** a
  connection LocalPaw opens through a proxy Home Assistant uses is answered to Home Assistant, so it times out
  anyway (the cause of LPW-22: 36 of 36 attempts failed through the owner's ESP32 proxy). Use a proxy Home
  Assistant does not use and turn the option on, or wait for the route through Home Assistant's own Bluetooth
  (ADR-0015, LPW-143). Anyone whose direct Bluetooth worked through a proxy because LocalPaw listened on it must
  turn the option on. The documentation, which said any proxy Home Assistant uses works, is corrected.
  Fixture-tested; the owner's logs and ESPHome's `bluetooth_proxy.cpp` are the evidence.

## 3.18.0

- **Petlibro feeders: Feed Now (LPW-104, third slice).** A One RFID or Granary feeder's card in the panel has a
  **Feed now** button with a portions picker (1 to 5 on the One RFID, 1 to 12 on the Granary; a model whose range is
  not known, like the Polar, has no button and refuses). It asks you to confirm, then sends `MANUAL_FEEDING_SERVICE`
  with `grainNum` **once**: it is never retried and never queued, the feeder must have been heard in the last five
  minutes, and a second ask while the first is unanswered is refused, so a double tap cannot feed twice. The receipt
  goes `sent`, `acknowledged` when the feeder answers, and `confirmed` only when its dispense event (type "feed now")
  says it finished, or `failed` if it says it did not. With no word after 90 seconds it is `unknown`: check the bowl
  before asking again. Also in the API: `POST /api/petlibro/command {serial, control: "feed_now", value: portions}`.
  **Not available from Home Assistant**: a command topic can hold a retained message that would feed again at every
  reconnect, so the topic is ignored for Feed Now. `reported`: the message comes from another project's notes and
  has not been seen on a feeder here; fixture-tested only, hardware-gated.

## 3.17.1

- **A fountain read through a Bluetooth proxy no longer shows as unavailable while a PetKit device still relays it
  (LPW-138).** An accessory set to *direct* was judged only by its last proxy attempt. But a D4 that relayed it
  before keeps doing so (a device ignores an empty list and keeps its old one), and those readings are merged
  whichever route they take. So a CTW3 whose proxy attempts all failed could show "unavailable" and the proxy error
  while fresh readings arrived every 30 minutes. It now counts as reachable if anything from it was merged in the
  last 90 minutes, and the Connection card says "still heard ... a PetKit device that relays it keeps reporting".
  The failure detail, retry time and Retry now button stay, because the proxy link is still failing. Not changed:
  whether the D4 should be told to stop relaying it. Fixture-tested; confirmed against a capture where event 53
  carried the CTW3's status every 30 minutes.

## 3.17.0

- **Direct Bluetooth: the panel now shows that it keeps retrying, and says why it fails (LPW-136).** A
  fountain read through a Bluetooth proxy that cannot be reached is retried on a back-off of at most 15 minutes,
  but the panel only showed the last error, so it looked as if nothing was happening. The Connection card now
  shows when it was last read (since LocalPaw started), how many attempts have failed in a row, and when the next
  attempt is. A failure is one plain sentence (no proxy could connect; it may be out of range, switched off, or
  held by another device), with what **each proxy said** behind a disclosure. After three failures in a row it
  suggests what to try (a proxy closer to the accessory, restarting the proxy, checking nothing else holds the
  fountain's one connection). **Read now** waits for the result, shows "Reading…", says it went through the
  Bluetooth proxy (it used to say "Asked the relay"), and is called **Retry now** while the last attempt failed.
  A reading you ask for pushes the next scheduled one a full interval out. Not in this release: choosing which
  proxy an accessory uses, and showing signal strength (filed separately). Fixture-tested; the proxy-to-fountain
  link itself is unchanged and still unverified on the owner's fountain.

## 3.16.0

- **Petlibro feeders: LocalPaw keeps a feeding plan and shows the next meal (LPW-104, second slice).** For a One
  RFID or a Granary feeder, `PUT /api/petlibro/plan` stores the owner's plan: meals at a **local** time, on some
  weekdays, a number of portions each (1 to 5 on the One RFID, 1 to 12 on the Granary; a model whose range is not
  known has no plan), and `GET /api/petlibro/plan?serial=` reads it back. Home Assistant gets a **Next meal**
  sensor for a feeder that has a plan. **The plan is stored and shown only: it is not sent to the feeder**, which
  keeps running the plan it already has, and the response says so (`on_device: false`). Because of that the clock
  guard from 3.13.0 still holds a drifted feeder rather than trusting this plan; it will start using it once a plan
  is sent. The conversion a sender will need is written and tested now: a device's plan is in **UTC** with the
  weekday *of the UTC time*, so a local 20:00 Monday in New York is a Tuesday plan, and the same local meal is an
  hour different in summer, so a plan has to be sent again when the clocks change. No panel editor yet. Fixture-tested,
  hardware-unverified: no feeder is on hand.

## 3.15.0

- **Petlibro feeders: LocalPaw now answers a feeder and records what it fed (LPW-104, first slice).** A feeder
  sends a `GRAIN_OUTPUT_EVENT` every time it dispenses and expects the cloud to acknowledge it, repeating its
  `execStep`; until now nothing did, so a feeder would have repeated the event. LocalPaw acknowledges it (and the wet
  food feeder's equivalent), never one that carries a `linkId`, and keeps the result: Home Assistant gets
  **Last fed** (when LocalPaw heard a finished dispense), **Last feed portions**, **Last feed result** (completed or
  not completed) and **Last feed source** (scheduled, feed now or the button) for a feeder. Only a finished
  dispense with a positive portion count counts as a meal. **Not in this release:** Feed Now, the feeding plan, skip
  and pause, or any control; a feeder still cannot be driven. Everything here is reported by the reference notes and
  has not been seen on a feeder (none is on hand), so it stays hardware-gated.

## 3.14.1

- **Petlibro: the shared code no longer assumes a fountain (LPW-117).** What differs between Petlibro's device
  families (which models belong to it, how its reports decode, which controls it accepts, whether its clock may be
  set) is now declared once, in `petlibro/families.py`; the service, the Home Assistant exporter, the device
  cards and the command API look a device's family up instead of naming the fountain. Nothing changes for a
  fountain: for the same device, the Home Assistant state document, entity list and every discovery payload are
  byte-identical to 3.14.0. A feeder is now recognised as one (its clock offset is shown, its card says feeder) and
  is refused a fountain control with a reason that says so (*this feeder has no 'pump' control*), where before the
  refusal said it was not a fountain. This is the groundwork for the feeder tickets (LPW-104 and on): a feeder
  still decodes no readings and has no controls until they land.

## 3.14.0

- **Petlibro fountains: flow mode and the light schedule's state (LPW-101).** A Dockstream reports how its pump
  flows: continuously, or in an intermittent mode that runs for some minutes and rests for some minutes. Home
  Assistant now gets a **Flow mode** select (continuous or intermittent) and two **Flow on minutes** / **Flow off
  minutes** numbers, and a **Light on a schedule** diagnostic. Writes go through the same command path as the pump
  and light, each with its receipt (sent, accepted, confirmed only by the fountain's own report), and the panel's
  command API takes them as `{control: flow_mode|flow_on_min|flow_off_min, value}`. Intermittent is sent together
  with the minutes the fountain last reported and is refused when it has not reported them, so a cycle never starts
  on minutes nobody chose. **Not in this release:** *setting* the light schedule. Its time format has not been seen
  on a device, and a guess could leave the ring light in a state that is hard to undo, so it waits (LPW-116).
  Reported, not yet seen on hardware: the owner's fountain reported continuous flow and a plain light, and nothing
  was written to it. The limits on the minutes are per model and unknown; 1 to 1440 only keeps an absurd value out.

## 3.13.0

- **Petlibro: the device's clock against LocalPaw's (LPW-110).** Every heartbeat carries the device's own time, so
  each Petlibro device now has a **Clock offset** diagnostic sensor in Home Assistant (seconds; positive means the
  device is ahead). A feeder that reboots can come back minutes behind, or behind a meal it already fed, and then
  feed again. For a **feeder** only, LocalPaw now sets the clock right when it is more than 30 seconds out, with
  these guards: it never does so when a scheduled feed lies between the device's clock and the true time, and it
  holds when it does not know the feeding schedule (it does not keep one yet, so today a feeder's offset is shown
  and the reason it was not set is logged), and it tries at most once in ten minutes. A fountain is only observed,
  nothing is ever sent to it for this. That a device accepts a time answer it did not ask for is inferred, not
  confirmed, and no feeder has been tested.

## 3.12.0

- **Petlibro: pump and light switches in the device drawer (LPW-86).** Open a fountain's Details and there is a
  **Controls** block with the two switches. A switch moves only when the fountain's own report shows the new
  value, and beside it the command's receipt says what happened: *sent*, *the fountain accepted it*, *done: the
  fountain reports the new value*, or, when it did not move, why (*not sent* with the reason, *the fountain
  refused it*, *no answer from the fountain yet*). Stopping the pump asks first; nothing is sent to a fountain that
  is not connected; a switch is disabled while its command is in flight and is free again after 12 seconds.
  Verified against a simulated fountain that answers as the real one did, in a browser; on the real fountain the
  same commands were confirmed from Home Assistant in 3.11.2.

## 3.11.2

- **Petlibro: commands now reach a fountain that has reconnected (LPW-99).** The first hardware test of the pump
  and light switches published the commands and the Dockstream 2 Cordless never saw them. It connects with a
  persistent MQTT session, as it does to Mosquitto, and reconnects while its old connection is still open;
  LocalPaw's broker then stopped delivering to the new connection, and the fountain does not subscribe again.
  Two changes, each tested against that case (and each shown to matter by removing it):
  - the Petlibro port asks the broker for a **clean session** on every device connection, so a command queued
    while a device was away is never delivered later;
  - the broker **subscribes the device to its own command topics** when it connects, whether or not the device
    does (`Petlibro broker: <serial> is subscribed to its command topics`).
  This is the likely cause of the switches flipping back, not a confirmed one: try the light again and send the log.

## 3.11.1

- **Petlibro: see what happens to a command.** First hardware test of the pump and light switches (a Dockstream 2
  Cordless): LocalPaw published the commands and the fountain neither answered nor changed, so the switches
  flipped back. This release adds what is needed to find out why, and fixes nothing else:
  - every receipt transition is logged at INFO (`Petlibro command 1a2b3c4d <serial>: sent -> acknowledged (…)`),
    so a test can be read from the add-on log instead of the panel API;
  - at `log_level: debug`, every Petlibro message is logged both ways (`Petlibro <- topic {…}` and
    `Petlibro -> topic {…}`), with network names, credentials, addresses and keys replaced by `***`.
  Set `log_level: debug`, flip a switch once, and send the log.

## 3.11.0

- **Petlibro fountains: pump and light switches.** In Home Assistant the pump and light are now switches (they
  were read-only in 3.10.0; the old read-only entries are removed, and the new ones have new entity ids:
  `switch.petlibro_<serial>_pump` and `..._light`). The panel API takes `POST /api/petlibro/command`
  `{serial, control: "pump"|"light", on}`.
- **Every command has a receipt**, in the same list as PetKit's (`GET /api/commands`): `sent` when it is
  published, `acknowledged` when the device answers it with code 0 (`failed` for any other code), `confirmed`
  only when the device's own report then shows the new value, and `unknown` if nothing comes back in 90 seconds
  (a late report still counts). Nothing is ever resent. A command is refused up front (`rejected`, with the
  reason) when the device is unknown, has been silent for five minutes, or LocalPaw's broker link is down, so
  nothing waits to fire later.
- **Not verified on hardware yet**: the writes follow another project's notes (the pump switch is inverted on
  the device, `0` runs it). Try them while watching the fountain.

## 3.10.0

- **Petlibro devices now appear in Home Assistant**, read-only: water (g and %, when the model reports them),
  battery (cordless), pump, light, low water, the filter date and Wi-Fi signal, as one Home Assistant device per
  fountain under the Petlibro manufacturer. An entity exists only for a reading the device has actually sent, so
  nothing shows "unknown" for a field a model lacks. They go unavailable when the device is quiet for five
  minutes and are announced again after Home Assistant's MQTT restarts. **No controls yet**: the pump and light
  need command receipts first, and nothing is sent to a Petlibro device.
- **Bluetooth proxy log**: the connect line now says how strongly the proxy heard the accessory
  (`heard it at -72 dBm`), to tell a weak link from an accessory that is busy with something else.

## 3.9.5

- **Petlibro: low water now follows the device's own level.** A real Dockstream 2 Cordless reports `lowWater`
  as 750 while its scale reads 2746 g: a level in grams, not a flag. "Low water" now shows only when the scale
  is below that level (the reading is inferred, and the card says nothing otherwise). The detail view lists the
  level as `low_water_below_g`.
- **The reply to LocalPaw's state request is now read.** The device sends it on its event channel, not the
  service channel, so its attributes (pump, light, filter date, battery, the level above) were only picked up
  from the device's own push before.

## 3.9.4

- **Petlibro: no more false "Low water".** The first device that connected (a Dockstream 2 Cordless, full at
  2748 g) was flagged low because the card trusted a `lowWater` field that is not in the notes this was written
  from. The field is still kept in the readings, and the card raises no alert from it until a log shows what it
  means.
- The log now names, once per field, each numeric or on/off value a Petlibro device sends
  (`Petlibro <serial> sent event/ATTR_PUSH_EVENT with currentWeight=…`), so what a model really reports can be
  read from a log. Text values are never logged.

## 3.9.3

- **Petlibro: a device that speaks MQTT 3.1 now connects.** The first hardware test showed the Dockstream 2
  Cordless opening with the old `MQIsdp` hello (MQTT 3.1), which the broker refused, so it never got as far as
  enrolment. The Petlibro port now has a small front door that upgrades that one hello to 3.1.1 and relays the
  rest unchanged; the PetKit broker is not behind it and keeps its strict check. The log says
  `Petlibro port: a connection from <address> as '<serial>' (speaks MQTT 3.1, upgraded)`.
- The Petlibro broker itself now listens on loopback only; the public port is the front door's.

## 3.9.2

- **Petlibro's default port is now 18830, not 1884.** The Mosquitto add-on publishes host port 1884, so a
  router redirect aimed there landed on Mosquitto, not on LocalPaw (seen on the first hardware test: Mosquitto's
  log showed the device's connection arriving and closing). If you set `petlibro_port` yourself, nothing changes;
  otherwise map the new port under Network and point the router redirect at it.

## 3.9.1

- **Petlibro: a connection is logged the moment it reaches the port**, even one that is then refused, so a
  redirect that does not land is told apart from a device that lands and is turned away.
- **A UniFi guide for the redirect** in `DOCS.md` and the wizard: Custom NAT (Destination NAT), not Port
  Forwarding, with the menu path per Network version and the Masquerade rule a same-network device needs.

## 3.9.0

- **Petlibro devices, experimental and reading only.** Turn on `petlibro_enabled` and LocalPaw runs a second,
  separate MQTT broker for them (it never touches the PetKit broker or your Mosquitto), answers what a
  Petlibro device expects of its cloud, and shows what it reports on the Devices page. **Add device, Petlibro**
  walks through redirecting the device at your router, enrolling its serial for two minutes, and watching it
  connect. The device's own login is learned once, kept private and never overwritten; only the serial you
  named can enrol. Written from another project's published notes and **not yet verified on a real device**;
  only the Dockstream 2 fountain is covered, and there are no controls, Home Assistant entities or history yet.
  See *Petlibro devices (experimental)* in `DOCS.md`.
- New options: `petlibro_enabled` (off), `petlibro_port` (1884), `petlibro_timezone`. New unmapped port 1884.
- The devices' clock follows, in order, `petlibro_timezone`, Home Assistant's own time zone (asked of the
  Supervisor), the container's `TZ`, then UTC, and the log says which. A time zone database (`tzdata`) is now
  a dependency, because the Alpine image has none and a named zone would otherwise silently fall back to UTC.
- Petlibro never takes a port LocalPaw already uses, and a failure in it (a busy port, a message it cannot handle)
  stops only Petlibro, never PetKit.

## 3.8.1

- **The secret check now follows the reference handshake.** Before the secret, LocalPaw asks the accessory for
  its device id (CMD 213) and pauses between steps, as the reference integration does; the log says whether the
  accessory is factory-fresh (id 0, which accepts a blank secret) or already set up, and what it answered when
  it refused a secret. A third form of the secret is tried last: the first eight characters of the account's
  secret as text. A wizard test that found the accessory but not the secret now says which.
- A proxy that cannot reach the accessory waits 10 s, not 20 s, before the next proxy is tried.
- **Note:** if another integration (the Home Assistant PetKit BLE one) has set the fountain up with a secret of
  its own, the account's secret no longer opens it; use the 16 hex digits that integration stores.

## 3.8.0

- **Several Bluetooth proxies.** A proxy has only a few connection slots and may not reach every accessory, so
  the new option `ble_extra_proxies` adds more (each with its address and key) next to `ble_proxy_host`. A scan
  listens through all of them at once, and says which proxy heard each accessory; a connection goes through the
  proxy that hears it best and falls back to the others when that one is full, out of range or down.
  Fixture-tested only.
- **Fix: the proxy scan could hear nothing.** LocalPaw asked the proxy for the legacy parsed advertisements,
  which a current ESPHome proxy may not send, and a proxy may serve only one advertisement listener at a time,
  which Home Assistant usually holds. The scan now asks for raw advertisements (reading the name itself), and a
  connection no longer needs to have heard the accessory first: with no advert it tries both address types.
  The scan says how many devices the proxy heard, and the log records it.
- **Proxy logs.** The add-on log now records reaching a proxy (name, ESPHome version, slots), each connection
  attempt and its result, the secret check, a wizard test's outcome, and why anything failed. Debug level adds
  every frame.
- Product photo for the Feeder D3.

## 3.7.0

- **Bluetooth proxy: read and control a fountain without a PetKit device.** Set `ble_proxy_host` (and the key,
  if its API is encrypted) to an ESP32 running ESPHome with `bluetooth_proxy: active: true`, then
  **Add device, PetKit, Add through a Bluetooth proxy**. The wizard listens through the proxy and lists the
  PetKit accessories it hears (with signal strength), asks for the pairing secret only if LocalPaw does not
  already hold it, and **tests the connection for real, showing a reading, before saving anything**.
  Readings, the Home Assistant entities and the controls work as for a relayed accessory.
- **An accessory is reached one way or the other.** Its page has a Connection card (Settings tab) to switch it
  to the proxy and back. Switching to the proxy leaves it out of its PetKit device's list, so that device stops
  scanning for it instead of competing for the one connection a fountain accepts. This also gives an ESP32
  feeder's accessory working controls, which an HTTP-only device cannot pass on.
- Cards for a direct accessory say "Direct, through the Bluetooth proxy" and show why when the last try failed
  (the proxy cannot hear it, the secret was rejected, another app holds the fountain).
- The "readings only" note for ESP32 devices now points at the proxy instead of saying it is coming.
- **Resilient to a flaky proxy.** The Bluetooth slot is released after an error, a cancellation or a proxy that
  stops answering (each release is time-limited); a proxy that rebooted is reconnected to on the next try; one
  failing accessory no longer disturbs the others' polling. Set the log level to debug to see every frame sent
  to and received from the accessory.
- An existing proxy that Home Assistant already uses works too, as long as it has a free connection slot.
- New dependency: `aioesphomeapi` (imported only when a proxy is configured; without one nothing changes).
- **Untested on real hardware.** PetKit's secret is 6 bytes and the accessory expects 8; LocalPaw tries zero
  padding at the end, then at the start, and logs which one was accepted. Please report what your fountain does.

## 3.6.0

- **The Pets page is about your pets.** Add a pet and give it a photo and a profile: name, kind (cat, dog or
  other), breed, sex, birthday (with its age), spayed or neutered, weight and notes. Pets are cards, and a card
  opens a drawer to edit all of it. The page works with no camera device at all; recognition is one more
  thing a pet can have, shown only when you own a device that does it, with the mugshots and the
  per-device switches kept as they were.
- **Links to other services.** A pet can be linked to its PetKit identity (pick one of the pet numbers a
  device reported that this app had no pet for; linking it names all those past events) and to pets in other
  services such as Petlibro or Tuya, by that service's own id. The other-service links are recorded for when
  LocalPaw supports them; nothing reads them yet.
- **The profile photo** is shrunk in the browser, stored apart from the recognition photos (a device is never
  offered it), and shown on the card, the drawer and the Timeline.
- Updating a pet now refuses a bad value with the reason (an impossible birthday, a weight outside 0 to 200 kg)
  instead of ignoring it. No existing data changes; the new fields are optional. An import from an old
  installation (`/share/localpaw-migration`) now also brings the profile photos (`avatars/`).

## 3.5.1

- **Brand logos and product photos.** The Add device wizard's brand tiles now show the PetKit, Petlibro and
  Tuya logos, and device cards show a photo for the T4 (Pura Max), T5, T6, D4 (Fresh Element Solo), D4S
  (Fresh Element Gemini) and the CTW3 (EverSweet Max 2). A model without a photo keeps its line icon. Photos
  sit on a white plate so they look right in dark mode. Brand names, logos and photos belong to their owners;
  LocalPaw is independent and not endorsed by them. See `docs/design/IMAGES.md`.

## 3.5.0

- **Activity is one place, laid out like Home Assistant's Activity page.** The Timeline now has a big date
  with *Today · Sunday* above it and a summary line, previous / **Today** / next buttons and a calendar
  button, a search box, the category chips with their counts, a spine down the day with a dot per session,
  and an **hour scale on the right** (newest at the top, a bar as long as that hour was busy; click an hour
  to jump to it, the current hour is highlighted). The session cards, photos and Debug info are unchanged.
- **A device dropdown on the right of the Activity bar** narrows both the Timeline and the Logs to one device.
  Log rows that arrive afterwards follow the filter too, and so does the log download.
- **A device's Timeline tab is that same timeline, filtered to the device,** instead of a button that sent you
  to Activity. Date buttons, search, chips and the hour scale all work in the drawer, it keeps updating live,
  and closing the tab or the drawer hands the Timeline back to the Activity page with its own device filter
  as you left it.
- **History is its own page** (Activity, History): the Device history and Feeding history cards moved there
  from the Timeline, open by default. Reading a past day is now just the Timeline's date buttons.

## 3.4.0

- **Adding a Bluetooth accessory now happens in the Add device wizard, not on the device page.** Choosing
  **Add through another device (relay)** shows the accessory step with the three ways in: **Import from
  PetKit** (copies the Bluetooth address and pairing secret from your PetKit account), **Move one I already
  added** (relay an accessory registered under a different device) and **Enter by hand** (type, address,
  secret, and under Advanced the identifier, poll interval and scan type). A done screen follows.
- **The device page keeps only what belongs to the device:** the list of accessories it relays (with unpair)
  and one button, **Add an accessory through this device**, which opens the wizard straight at the accessory
  step with that device already chosen. The forms and their buttons were removed from the device page; the
  endpoints they used are unchanged.
- **Set up over Bluetooth is switched off, with the reason, when this browser cannot do it.** On a page that is
  not served over HTTPS the option shows **Needs HTTPS** with the explanation right under it, and in a browser
  without Web Bluetooth **Chrome / Edge only**, instead of letting you go two steps in before saying so. The
  Get ready step keeps the same warning for anyone who ends up there anyway.

## 3.3.0

- **Settings is organised into sections** with a menu on the left: **Connection** (version, addresses, broker and
  Home Assistant link), **Storage** (media and history retention), **Diagnostics** (the traffic-capture switch
  and the capture files together), **Cloud proxy** (proxy mode, its guards and the blocked attempts),
  **Patchers** and **Bluetooth set-up** (the classic form; the Add device wizard is the guided way).
  Everything that was on the old Setup, Capture, Patchers and Provision pages is still there, in one place.
- **The traffic-capture switch moved** from the old Setup page to Diagnostics, next to the files it produces.
- **Activity has a title and the Timeline / Logs switch beside it.** If the event store is not running, the
  Timeline says so instead of failing silently.
- Wording across the panel no longer refers to tabs that were renamed (Setup, Provision, Log).

## 3.2.0

- **Add device is now a guided wizard.** Press **Add device** and choose the brand (PetKit today; Petlibro and
  Tuya are shown as coming soon), then how the device will connect, then follow the steps.
  - **Set up over Bluetooth:** get the device into pairing mode, enter the Wi-Fi name, password and server
    address, and watch a progress bar with named stages (choose the device, connect, identify, send the
    details, join Wi-Fi, finish, wait for it to call LocalPaw). A done screen opens the new device. If it does
    not show up, the wizard says so and offers to keep waiting; the log stays under Details.
  - **Add through another device (relay):** pick the feeder or litter box that will relay for a fountain or
    purifier (it says which ones talk HTTP only), and the wizard opens that device's Settings, where the
    accessory is added.
  - Bluetooth proxy and "point an already-connected device at LocalPaw" are listed as coming. The wizard is a
    list of brands, methods and steps, so adding one does not change the rest.
- The Wi-Fi password is kept only in the open wizard and is never logged. The Settings, Bluetooth set-up page
  still works and shares the same engine. Brand tiles use `static/brands/<brand>.png` when present, else the name.

## 3.1.0

- **The device drawer is now four tabs** instead of one long page: **Overview** (identity, actions, readings),
  **Settings** (controls, timezone, schedules, scheduled feed, Bluetooth accessories, sounds, media capabilities),
  **Advanced** (product key, debug logs, diagnostics and raw payloads, the raw command box, remove device) and
  **Timeline**, which opens Activity filtered to that device. A tab with nothing in it is hidden, and a
  Bluetooth accessory shows Overview and, when it has controls, Settings. Nothing was removed or renamed;
  every control keeps its place inside its tab. A link like `#d3/settings` opens device 3 on a tab.

## 3.0.0

**Breaking: the project is now LocalPaw everywhere.** The add-on slug, the container image, the Python
package, the MQTT topic root and the compose service were renamed from the old PetKit Local names. Devices
need no change: they keep calling your Home Assistant address and ports. Home Assistant entities keep their
unique ids, so they and their history survive.

- **Add-on slug** `petkitlocal` is now `localpaw`. Home Assistant treats this as a different add-on, so an
  existing install does not update in place: back up, put its data in `/share/localpaw-migration`, install
  LocalPaw, and it imports that data at its first start (devices, history, pets, panel settings; not the add-on
  options). The exact steps are in `docs/MIGRATION.md`.
- **Image** is now `ghcr.io/eduardoribeiro/localpaw`.
- **MQTT topics** moved from `petkit-local/...` to `localpaw/...` (state, availability, events, commands,
  pets). Home Assistant picks up the new discovery configs by itself; anything of your own that subscribed
  to the old topics must be updated.
- **Python package** `petkit_local` is now `localpaw` (the command is `localpaw`); the standalone compose
  service and container are `localpaw`.
- Unchanged on purpose: entity unique ids (`petkit_{id}_{key}`), the data file names (`petkit.db`,
  `devices.json`, `ble_devices.json`), the device-facing bucket path and names, and every API path.

## 2.15.0

- **A Bluetooth fountain relayed by an ESP32 device is now clearly read-only.** An ESP32 litter box or
  feeder (T3, T4, D3, D4, D4S, Feeder, Feeder Mini) cannot reach this app's MQTT broker with stock
  firmware. It still relays a fountain's readings over HTTP, but a command has no way through. Before
  this change, a switch flipped in Home Assistant was sent to a topic nobody listens on. It waited about
  30 seconds, was reported as delivered, and snapped back. Now:
  - the write is refused straight away, with the reason in the log;
  - the fountain's controls show as unavailable in Home Assistant while its sensors stay available;
  - the panel shows the device and the fountain as **readings only**, both in the add-device guide and
    in each drawer, and offers no controls that cannot work.

  Direct Bluetooth control through a Home Assistant Bluetooth proxy is coming. The same rule applies to
  a Linux relay that is between MQTT sessions; its controls come back when it reconnects. Entity ids are
  unchanged.
- **The add-on no longer polls a relay that is not on MQTT for accessory readings.** Such a relay sends
  them unprompted, and the poll was an MQTT message it never received.
- **EverSweet Ultra AI (W7H):** the clean-water and waste tank states now read "not empty"/"empty" and
  "not full"/"full" instead of bare numbers, as observed on a live unit (upstream PR #60). Any other code
  is still shown as its number. **Tray Full** is no longer styled as a problem, because a full drinking
  tray is the normal state.

## 2.14.0

- **A new Devices page.** Devices now appear as cards: a picture (or an icon), a connection badge, the
  urgent thing first (for example "Waste bin full" or "Hopper 2 is empty"), two key readings, and the
  quick actions that answer it (Scoop; Feed 1 and Feed 2 on a two-hopper feeder). The gear or Details
  opens that device's full panel in a side drawer, unchanged. A Bluetooth accessory is its own card and
  says which device relays for it. If a product image `static/devices/<codename>.png` exists it is used.
- **Add device** opens a short guide: Bluetooth set-up, or add through a relay. Bluetooth proxy and Wi-Fi
  devices are listed as coming.
- **The top bar is regrouped, nothing removed:** Devices, Pets, Activity (Timeline or Logs) and Settings
  (General, Capture, Patchers, Bluetooth set-up). A light/dark switch overrides the system setting.
- New read-only `GET /api/cards` feeds the grid. No device behaviour, entity or topic changed.

## 2.13.2

- The add-on's Configuration tab now shows a readable name and explanation for every option instead of
  the bare keys. The advanced ESP32 MQTT hostname option now says it needs DNS and has no effect while
  proxy mode is on. Nothing else changed.

## 2.13.1

- A Bluetooth accessory you add, move or remove is now picked up sooner by a parent that polls over HTTP.
  For 15 minutes after the change, `dev_ble_device` asks the parent to come back after 60 seconds instead of
  an hour (an empty list is answered exactly as before). It is untested on an ESP32; a parent that ignores
  the hint simply keeps its old schedule.

## 2.13.0

- **Optional panel sign-in.** New add-on options `panel_auth` (`off` by default) and `panel_token`. With
  `panel_auth: token` the web panel and its API need the token: a browser signs in once and keeps a 7-day
  session, scripts send `Authorization: Bearer <token>`, and the Home Assistant sidebar needs nothing extra
  because Ingress is trusted. Wrong tries are throttled, writes from a browser carry a CSRF header, and the
  token is never logged or returned. Nothing changes unless you turn it on, the device API, bucket and
  broker are unaffected, and it cannot be switched on or off from the panel. Standalone: `--panel-auth token`
  with `LOCALPAW_PANEL_TOKEN` in the environment. See DOCS.md, "Panel sign-in".

## 2.12.0

- A Bluetooth accessory relayed through a device that talks HTTP is now read. A CTW3 bound to an ESP32
  feeder (a D4) was relaying its battery, filter and pump readings in `dev_event_report` event 53 and
  nothing decoded them; they now reach the accessory's entities exactly as relayed MQTT frames do.
  Writing to such an accessory is still untested.

## 2.11.0

- Bluetooth fountains: adding one is now guided. **Import from PetKit** leads the accessory card, and when
  PetKit answers `704` (the device was never added to a PetKit account, as with a feeder you provisioned
  only through this add-on) the panel says so and tells you to import on a device that is in your account.
  An accessory registered under another device can be moved with one click, **Relay through this device**,
  which changes only which device relays it. The by-hand form is renamed **Add by hand** and says to use
  Import first. A device that polls over HTTP picks up its new list on its next fetch, which can be up to an
  hour away.
- The panel API no longer returns a Bluetooth accessory's pairing secret (it returns `secret_set`), nor in the
  copy of the relay-list entry it shows. The secret lets whoever holds it operate the accessory over
  Bluetooth; the devices themselves still receive it.
- T4: event 19 is now labelled **Deodorizing started** (graded `inferred`). A week of T4 1.652 reports shows it
  after every toilet visit and about 32 seconds before the deodorizing completion; no firmware name is known
  and no other litter box is affected. The T4's Home Assistant "cleaning event" entity now declares this one
  extra event type; entity keys and ids are unchanged.
- Fresh Element Solo (D4, firmware 1.255) is listed as confirmed working locally. A scheduled midnight meal did
  not run and its amount key is unconfirmed; see TODO.md.
- A D4 now receives its MQTT credentials as the flat block PetKit's own cloud sends it, instead of the
  `ali`-wrapped one. This may let a D4 reach the local broker; it is untested on hardware. A D4 that
  works over HTTP keeps doing so if it ignores the change.

## 2.10.0

- Renamed to **LocalPaw** (formerly PetKit Home). Display text only: the add-on and repository names, the
  panel title and heading, the README and docs, and the website. Nothing an installation depends on
  changed: the add-on slug, container image, MQTT topics, Home Assistant entity ids and unique ids, device
  identifiers, storage paths and API routes are exactly as before, so updating needs no migration.
  LocalPaw still supports PetKit devices only; see `docs/MIGRATION.md`.
- New logo: a paw print inside a house, replacing the dog's head. It is used for the add-on icon and logo, the panel
  header and favicon, and the website. Only the artwork changed; nothing the add-on stores or exposes did.

Upgrade note: the add-on keeps its slug, image, data and settings, so it updates in place; only its name in
the Home Assistant add-on store and sidebar changes. Home Assistant entities, device ids, MQTT topics and
automations are untouched. The repository is listed as "LocalPaw Add-ons". The GitHub repository is still
named petkit-home, so existing links keep working. Nothing in this release changes device behaviour.

## 2.9.0

- New read-only, versioned API: `GET /api/v2/devices`,
  `/api/v2/devices/{id}`, `/api/v2/devices/{id}/capabilities` and
  `/api/v2/commands/{id}`, with ids like `petkit:123`. An unknown online state
  is `null`, never `false`, and BLE accessories name the parent that relays
  them. Nothing on v2 changes a device. The existing `/api/*` routes are
  unchanged.
- W7H: Deep Clean (`start_action: 4`) and Reset Circulation Pump buttons, plus
  Deep Clean Stage, Last Deep Clean and Last Deep Clean Result sensors, from
  the official app's capture (upstream PR #54 / issue #52). The panel asks for
  confirmation and says that boiling water must be poured in; without it the
  run aborts and latches a pump fault that Reset Circulation Pump clears. A
  queued Deep Clean expires like any other actuator command.
- Command receipts now use evidence the devices already send: a matching
  MQTT `_reply` marks a command `acknowledged` (received, effect unproven); a
  feed report echoing our feed id with a dispensed amount marks it
  `confirmed` (zero dispensed stays `acknowledged`, with the result); a
  `property/post` showing the written value marks a settings write
  `confirmed`. Nothing is inferred beyond that.
- Every command now goes through one delivery path that records a receipt
  (`queued`, `sent`, `expired`; MQTT stops at `sent`, because the broker
  reports nothing more). The panel's command response adds `request_id` and
  `state`, and `GET /api/commands` / `/api/commands/{id}` show recent receipts
  (in memory, read-only).
- A feed, cancel-feed or `start` action (clean, dump, deodorize, W7H jobs)
  waiting for an HTTP device's next poll is dropped after 60 seconds instead of
  running whenever the device returns. Settings writes are unaffected.
- Internal restructuring toward supporting more than one manufacturer: shared
  contracts for devices, capabilities and commands, a PetKit adapter that owns
  the device-facing MQTT transport, and the command builders moved out of the
  Home Assistant package. Home Assistant entities, unique ids and topics are
  unchanged (pinned by a test against all 729 discovery configs).
- Upgrade: on first start the history episodes table gains `manufacturer` and
  `native_id` columns and existing rows are filled in. It is additive and
  idempotent; downgrading simply ignores the new columns.

Upgrade note: a feed or clean queued while an HTTP-polling device is
unreachable for more than a minute is now discarded instead of running on its
next poll; the receipt shows `expired`. None of this has been validated on
physical devices yet; please report anything odd with scheduled or manual
feeds, W7H buttons or command status after upgrading.

## 2.8.0

- W5/CTW3 behind a relay parent: writes now wait for the parent's
  `ble_relay_over(result=0)` before the frame is sent (it was forwarded into a
  link that was not up yet, so mode writes never applied), the cmd-220 mode
  payload is `[power, mode]`, and a write is resent at most twice when the
  accessory does not answer. Controls no longer reflect a write optimistically;
  a confirmation read is requested and the panel shows the choice as pending
  until the device reports it (upstream PR #60, field-verified there on a W5
  and a CTW3). Home Assistant writes run beside the command loop, so a silent
  accessory no longer delays other commands.
- D4H/D4SH: the `dev_state_report` reply's `time` carries the device's own UTC
  offset instead of `+0000`. Their firmware sets its clock's timezone from it,
  so scheduled meals fired hours late on a non-UTC install (upstream PR #30,
  confirmed there on a D4H2). Other models keep `+0000` pending evidence.
- T5, D4H, D4SH and W7H: when the offset comes from the device's locale (no
  manual override), it is pushed again as a string `property.set{timezone}`
  when DST changes it, at most once per change, and forgotten at the next
  signup (upstream PR #47). Nothing reaches PetKit. The panel's manual push now
  shares the same code and the timezone view shows what was last pushed.
- D4H/D4H2: scheduled meals are served with the single `a` amount the
  firmware reads instead of `a1`/`a2`, which ran the feed cycle and dispensed
  nothing (upstream issue #36 / PR #29). `a` is the device's raw unit (about 10
  per portion, per one capture), so the editor shows "Amount" and a new meal
  defaults to 10; a legacy `a1` is read as `a` when re-saved. Dual-hopper and
  ESP32 single-hopper feeders are unchanged. Hardware-unverified here.
- W7H: remove Water Change. It sent `start_action: 5`, which the official app
  never sends and which crashed the device (watchdog reboot) every time it was
  captured on firmware 456 (upstream PR #39). The command can no longer be
  built, the panel refuses it on the raw-command path and refuses litter-box
  actions on a W7H by name, and its Home Assistant entity is cleared on the
  next discovery publish. A reported water-change mode is still decoded.
  Hardware-unverified here.

Upgrade note: the W7H Water Change button is removed, so an automation that
presses it will stop working. None of these changes has been validated on
physical devices yet; each comes from an upstream report or capture and passes
the automated tests. Please report anything odd with W5/CTW3 controls, D4H
schedules or device clocks after a daylight-saving change.

## 2.7.0

- Browse retained device reports, readings and observed summaries from the
  Timeline with device, date and type filters and pagination.
- Add observed daily/monthly toilet-visit and cleaning-completion summaries
  with retained-history and pruning bounds; completeness remains unknown.
- Retain shared device event reports and selected timestamped readings with an
  independently configurable age limit and a filterable, paginated local API.
  Backfill only events still in the database; historical coverage stays unknown.
- Scope event retry deduplication to the reporting device.
- Declare numeric HTTP event types in Home Assistant per device model.
- Refresh the panel and website with the Home Assistant blue design direction.

History coverage is unknown; offline activity may be missing. MQTT event reports
are retained but excluded from the new visit and cleaning counts until their
semantics are hardware-verified. The new history behavior has not yet been
validated on physical devices.

## 2.6.0 — 2026-12-01

- Show D4S feeding history by day or month in the Timeline.
- Keep bounded service diagnostics across restarts without recording runtime
  log arguments or exception messages.
- Update linked K3 consumables from HTTP telemetry and event snapshots.
- Learn supported settings from redacted proxy traffic without changing the
  forwarded commands or overwriting newer local settings with cloud snapshots.

## 2.5.0 — 2026-12-01

- Preserve D4S feeding completion contributions independently of raw event
  retention, and backfill retained events when the service starts.
- Add a local daily and monthly per-hopper portion history API. Feeding origin
  and history coverage remain unknown when the device cannot establish them.
- Identify completed manual D4S feeds from panel or HA commands when the feeder
  echoes their unique command ID; unmatched reports remain unknown.

## 2.4.2 — 2026-12-01

- Correct the add-on store description heading and use a dog icon in the Home
  Assistant sidebar. The sidebar accepts an MDI icon, while the actual logo is
  shown in the add-on and panel.

## 2.4.1 — 2026-12-01

- Rename the add-on and panel to PetKit Home, with clearer fork attribution.
  Existing add-on, MQTT, and entity identifiers remain unchanged.
- Add the PetKit head logo to the add-on and web panel.

## 2.4.0 — 2026-12-01

- Treat a reporting D4S with neither feeding nor eating active as idle, while
  retaining the separate Feeding, Eating, Error and Home Assistant availability
  entities for its more specific live conditions.
- Fix feeder schedule weekday editing: the panel now writes the feeder's `re`
  field rather than an unused `repeats` field.
- Keep focus in schedule time and meal-amount fields while editing, so a
  partial value cannot trigger a repaint and save an unintended time.
- Reject blank or invalid schedule times and portion counts on Save, rather than
  silently submitting the prior valid value held by the live editor.

## 2.3.0 — 2026-11-29

- Retain the last reported device telemetry across add-on restarts and replay it
  to Home Assistant after its MQTT connection returns, so previously reported
  readings do not become unknown while a device is waiting for its next state
  report.
- Keep HA availability, MQTT transport sessions, command queues and contact
  timestamps live-only; restored telemetry is marked as cached in the panel and
  never makes a device appear online.
- Preserve feeder daily totals and their feed-episode retry ledger across a
  restart, preventing a repeated completion report from being counted twice.
- Require fresh T4 idle and occupancy readings before allowing litter-level
  calibration after restoring cached telemetry.
- Show D4S feeding/eating activity and separate hopper readings from device
  snapshots. Interpret a D4S result 4 as an inferred empty-hopper stop.
- Show D4S dispensed totals in portions instead of grams, based on observed
  feeds from both hoppers. Actual food weight varies with the kibble.

## 2.2.6 — 2026-11-29

- Decode quoted D4S event reports and their state snapshots, and avoid counting
  repeated feed-completion reports more than once.
- Identify D4S eating-start and eating-end events from observed state changes.

## 2.2.5 — 2026-11-28

- Prevent proxy replies from exposing standby MQTT hosts and broker IP addresses,
  and keep Aliyun credentials separate from PetKit broker credentials.

## 2.2.4 — 2026-11-28

- Fix Home Assistant MQTT event entities and prevent transport credentials from
  being included in event attributes. HTTP event types remain unsupported by HA.
- Allow a device's MQTT product key to be set in the panel when its firmware
  requires the key observed from PetKit.
- For new ESP32 devices in proxy mode, retain the product key returned by
  PetKit while continuing to use local MQTT credentials and server addresses.

## 2.2.3 — 2026-11-28

- Add T4 litter level calibration support, including a Home Assistant button to
  finish calibration, status reporting, and calibration event handling.
- Add an optional Aliyun-style MQTT hostname for ESP32 devices and correct T4
  MQTT credential responses.

## 2.2.2 — 2026-11-24

- Fix MQTT TLS broker startup with newer amqtt releases.

## 2.2.1 — 2026-11-24

- Add local support for the Fresh Element Gemini D4S dual-hopper feeder,
  including manual feed controls and its provisioning response (upstream PR #43).
- Publish the add-on and container image from the eduardoribeiro fork.

## 2.1.0 — 2026-08-12

The YumShare Dual-Hopper (D4SH) camera feeder is now confirmed working, and most
of this release is what that took: real feed schedules, custom sounds, its camera
recording, its event codes, and a pile of routing and response-shape fixes found
against live captures. It also adds two-way talk — the panel's microphone to the
device speaker — and models the single-hopper YumShare Solo (D4H) as its own
thing rather than a Dual-Hopper with a hopper removed.

- **Two-way talk (intercom).** A new device patcher installs a local audio sink
  so the panel's microphone can reach the device speaker — real two-way audio
  without PetKit's cloud, which routed talkback through Agora. Listening already
  came from the local camera stream; this is the missing half. The panel
  transcodes the browser mic to the device's format and streams it to a small
  listener the patch installs, which hands it to the firmware's own audio player.
  Verified end to end on a live D4SH. Half-duplex by design (the echo
  cancellation lived on the cloud path), and the listener is unauthenticated on
  the LAN while the patch is applied — apply it on a trusted network only.

- **The YumShare Solo (D4H) is modelled as a single-hopper feeder** rather than a
  Dual-Hopper with one hopper taken away. It gets one hopper-level sensor reading
  its singular `food` field and keeps the family's Food Low sensor, where the
  Dual-Hopper gets two hopper levels and per-hopper feed controls. This is
  inferred, not measured — no D4H has ever reported to the add-on — so it bets
  the device reports like a plain single-hopper feeder; every guessed site says
  so in the code and points back to the Dual-Hopper shape for when one is
  captured.

- **HTTP event codes are read per device category.** The same `event_type`
  number means different things on different hardware, so it is now mapped per
  category: feeder `3`/`4` (feed started/over) and the camera-feeder snapshots
  `5` (eating started), `7` (motion) and `8` (pet appeared); fountain `5`/`6`/
  `20`/`24`; and litter BLE-relay `51`/`53`. The feeder snapshot numbers are
  graded inferred — the firmware does not carry the number as a literal, so they
  were read from the recordings attached to each event, not confirmed against the
  binary. A value with no mapping stays a number rather than borrowing another
  category's label.

- **Devices can be deleted from the panel**, with their Home Assistant entities
  cleaned up instead of left orphaned. A device's IP is now learned from its
  event and state reports — which is what the patcher and camera features need to
  reach it — and event snapshots appear in the panel's live log.

- **A camera feeder stopped recording its feeds.** 2.0.x renamed the recording-
  window field it serves from `cameraMultiNew` to `cameraMultiRange`, on the
  theory that `dev_multi_config` used a different key than `dev_device_info`.
  It does not: the D4SH parses the window with `pk_parse_cameraMultiNew_func`,
  which keys on `cameraMultiNew` and stores it internally as `cameraMultiRange`
  — so serving the internal name reached no parser, the window stayed empty, the
  camera never armed (`cameraStatus` 0), and every feed reported `media: 0` and
  uploaded nothing. Restored to `cameraMultiNew`; confirmed live on a D4SH that
  the camera re-arms and feeds record and upload again. Litter boxes and the W7H
  fountain keep `cameraMultiRange`, which is right for them.

- **A feeder's scheduled meals fired two hours late (or on the wrong day)
  because we told it the wrong timezone.** A device that only ever got a zone
  NAME over BLE (`locale: "Europe/Warsaw"`) and never a numeric offset reports
  that offset as `0`, so a box plainly in Warsaw told us it was in UTC — and we
  served UTC straight back in `dev_device_info`, leaving its clock two hours
  behind. The offset is now recovered from the zone name the device itself
  reports, which is unambiguous and — unlike a number frozen at provisioning —
  stays correct across DST. Separately, the panel's timezone push only ever
  went over MQTT, so for a feeder that talks HTTP it was a silent no-op; it now
  falls back to the heartbeat queue like every other command, and the value
  stays a JSON string (a number is a no-op in the firmware's parser).

- **Feeder meal times were being sent in the wrong unit — a meal set for 18:02
  fed the cat at 00:18.** A meal's `t` counts SECONDS since local midnight on
  the wire (the cloud's `n_46560` fires at 12:56:00 — confirmed against 21 real
  responses captured 2026-08-12); the schedule editor stored MINUTES. Schedules
  saved with the old editor are converted once, automatically. `dev_feed_get`
  now also mirrors the cloud's bookkeeping exactly: `latest` lists only feeds
  firing today or tomorrow, `nextTick` is the last listed feed's countdown (or
  the cloud's 86340 constant when nothing is coming up), and `itemJsonString`
  is serialized with the cloud's own key order — so what the feeder fetches
  after a schedule change is now indistinguishable from the cloud's answer.

- **A device that has never had a PetKit id can now register.** A device is
  given its id by PetKit at first registration and repeats it forever after;
  one that never reached PetKit has nothing to repeat, and was answered with
  a 400 it would retry against forever. Second-hand units sold as "broken"
  are often exactly this. It now gets an id derived from its MAC — the same
  one every time, so a retry does not register a second device, and it
  survives a lost `devices.json`. Ours open with `4` where PetKit's open
  with `3`, so the two can never be confused. A blank serial number is fine
  too. Only a device offering no stable identifier at all is still refused.
- **Reset N50 from the panel now records the replacement date.** The panel and
  Home Assistant reached the same button through two different code paths, and
  only Home Assistant's recorded anything. The N50 has no field in any device
  report, so that record is the countdown's only possible source — pressing the
  panel button sent the device command and changed nothing visible. Both
  request forms now go through one handler, and a test holds them to the same
  side effects.
- **A cleaning cycle that stops because the bin is full no longer reads
  "canceled (kitten mode)".** `result: 4` is a full bin — it appears only
  alongside `err: "full"`, on two device families. The kitten-mode label had
  borrowed that slot as a lookup constant for a different case (`result: 3`
  with a `kitten` flag), which still reads correctly.
- `result` values outside the cleaning table are no longer given a cleaning
  cycle's vocabulary. The same field carries a different meaning per event —
  a BLE relay's `1` is not "terminated" — so an unmapped value stays a number.
- Proxy mode no longer confuses two different things both called `capability`:
  the upload credentials in an STS response and the cloud-storage window in
  `dev_device_info`. Matching on the key alone replaced one with the other.
- New proxy option, off by default: **Keep recording locally**. An expired
  PetKit subscription arrives looking like a valid configuration and silently
  stops a camera recording; this answers with our own standing window instead.
  Off by default because an expired window is a fact about someone's account,
  and overriding it is a decision rather than a transport detail.
- **A Purobot Ultra now reports its bagging mechanism.** Six fields it sends in
  every single state report were read by nothing — bag state, packing, bagging,
  seal door, bin store and bags left. They are published raw and marked
  diagnostic, because nothing names what their values mean and a label here
  would be invented. `t6` only; no other litter box has the hardware.
- The add-on now says in its log where it keeps persistent state, or warns
  loudly that it is keeping none. That distinction is invisible until a restart
  loses something, and the patcher list is the part that cannot be rebuilt from
  the device afterwards.
- The contributing guide's warning about captures now names what is actually in
  them: a Purobot Ultra puts a cartridge credential in every state report, every
  camera event carries the key its media is encrypted with, and the Wi-Fi block
  rides along with every event rather than only the state reports.
- **A W7H's schedules exist.** The fountain was served an empty
  `dev_multi_config` and so had no schedule editor at all — the card simply did
  not appear. It now gets the seven ranges its firmware reads, five of them
  confirmed by watching PetKit's own cloud write them. Two more are real fields
  the firmware knows and no capture has ever shown a value for, so they are
  deliberately still not sent: this reply is repeated on every poll, and an
  invented window would overwrite the owner's on every one of them.
- The fountain's drain and flush times moved into the Schedules card, next to
  the periods. They were under Controls, which described where we store them
  rather than what they are.
- **A device's timezone can now be set from the panel, and it actually moves the
  clock.** Until now a box provisioned before the Bluetooth payload carried a
  timezone burned UTC into its video watermarks until it was provisioned again;
  the documentation said that was the only way. It is not — a `property.set`
  does it at runtime, provided the value is sent as a **string**, which is what
  the firmware's parser reads. Verified on hardware: as a number nothing
  happened; as a string the watermark moved within half a minute. Devices tab →
  Timezone. The device reports back to one decimal, so 5.75 reads as 5.8.
- **"Times Dispensed" and "Total Dispensed" finally hold a value.** No feeder
  reports those totals — on PetKit's own service the cloud sums them from the
  feed events, so being the cloud means doing the same. They count per day,
  following the device's own reading of the date, and a jammed feed that
  dispensed nothing counts as nothing. A dual-hopper reports per hopper, and
  both are counted. They also carry a statistics class now, so a midnight
  rollover is not recorded as the value falling.
- **"Desiccant Days Left" counts down.** The sensor and its Reset button both
  existed and nothing connected them; the pack has no representation in the
  device protocol, so the date we record is the only possible source.
- **A camera feeder should now upload what it records.** Three separate things
  stopped it, all reported independently from a D4H and a D4SH: the block that
  tells a device its cloud storage is active was sent only to camera litter
  boxes; the schedule that gates recording was sent in the wrong one of the two
  shapes that field family uses, so the device kept `camera: 1` while logging
  "camera not enable"; and the three upload enables a feeder needs were never
  seeded, which the firmware reads as off. Panel switches (below) push them to a
  feeder that is already running. Confirmed live on a D4SH: with the recording
  window fixed the camera re-arms and feeds upload again.
- **The CA patcher no longer leaves stale copies of our certificate behind.**
  Re-applying it used to be an error; now it replaces. That matters because the
  device anchors on the FIRST certificate whose subject matches, so an old copy
  in front of the current one fails verification while the right one sits
  further down, unread — indistinguishable from a broken certificate.
- The TLS certificate now names the address devices are actually told to upload
  to, not just the host's own detected IP. Those agree on a plain install and
  part company behind a reverse proxy, on a multi-homed host, or when the
  address is configured as a name. An existing certificate is never re-issued
  silently — that would invalidate the copy already patched into every device —
  but the add-on now says so in the log.
- A Timeline filter chip is hidden while it has no events and is not the one
  selected. With eight of them a row of permanent zeros ran off the edge of
  the card.
- **A feeder's and a fountain's events now form cards.** Grouping starts at the
  events allowed to head one, and feeding and drinking were not among them — so
  every meal arrived as three unrelated rows (`feed_start`, `feed_over`,
  `eat_over`) instead of one card, on both transports. The session id that ties
  them together was already correct and simply unused.
- **Feeding, Drinking and Cleaning are filter chips.** They belonged to no
  bucket at all, so those cards showed under "All" and were reachable from no
  other filter — a water refill could only be found by scrolling past it.
- **A card is headed by the time the device says, not the time we received it.**
  Only a toilet visit carries the field that was being read, so every other kind
  of card showed its arrival: on a reported T6, 14:20:19 for something the
  device and its own video watermark both put at 14:19:58.
- **The Debug view's timestamps follow the browser, like everything else on the
  page.** They were formatted in the container's timezone while the card above
  them used the reader's, so an install whose container runs UTC showed one
  instant twice, two hours apart, in adjacent rows.
- The two W7H time-of-day fields step by a minute instead of a second; every
  value they have ever carried is minute-aligned.
- **The Timeline no longer rebuilds itself out from under you.** It refreshes
  400 ms after every event and media frame, and it used to do that by replacing
  the entire view — so on an install with several talkative devices a playing
  video restarted constantly, "show N more steps" collapsed the instant it was
  opened, and the device dropdown closed under the pointer before anything could
  be selected. Cards are now reconciled by id and left alone when their contents
  have not changed, a video whose source is unchanged is carried across rather
  than re-created, and the filter counts are written only when they differ.
- **Changing one setting no longer erases the rest.** A write records only the
  field it changed, and both the device's `dev_device_info` answer and the Home
  Assistant state document substituted that stored dict for the seeded defaults
  instead of merging. So the first change to any setting cut the block the
  device reads as its whole configuration down to a single key, and left every
  other switch, number and select in Home Assistant reading "unknown". Worst on
  a fountain, which reports no settings of its own to refill it with.
- **`dev_upload_file_info` (non-v2) is now routed.** The D4SH calls this
  endpoint alongside v2 (4 requests in a capture), and it was falling through
  to the catch-all — so those media uploads never reached the pipeline.
- **`dev_iot_device_info` returns the ali-wrapped format.** The cloud returns
  `{ali: {...}}` for every device, including those calling the "ESP32" endpoint.
  The previous flat format was an assumption from localkit that no capture
  supported. D4SH reads `result.ali.mqttHost`, so flat = null MQTT host.
- **`dev_feed_get` nextTick is now relative.** Was `now() + 7200` (an absolute
  timestamp the device added another `now()` to, yielding ~56 years). The cloud
  returns `86340` (relative seconds). Fixed to `7200`.
- **`dev_attire_over` returns `1`, not `[0]`.** The real cloud returns an
  integer; the array was copied from an older unverified capture.
- **STS `deviceType` is per-device.** Was hardcoded 21 (T5); the cloud returns
  25 for a D4SH.
- **Camera feeder now has individual media switches.** `Enable Feed Video` (a
  one-way button) is replaced by `Feed Picture`, `Eat Video`, `Voice Prompt`,
  `Quiet Voice Prompts`, and `Do Not Disturb` — each confirmed as independent
  0/1 in a D4SH proxy capture.
- **`FEED_RESULT` codes 3 (blocked) and 11 (nothing dispensed) are mapped.**
- **Feeder error flags are labelled.** `blk_f` now reads "Food outlet blocked"
  instead of the raw firmware abbreviation. All 8 D4SH `err{}` keys are named.
- **12 missing feeder settings seeded** from a D4SH cloud capture, and
  `factor: 10` removed (cloud sends none).
- **Custom sound upload.** Camera feeders can upload audio files through the
  panel, select and play them on the device. `dev_sound_get` serves them with
  local download URLs instead of the previous empty list.
- **Feed and cleaning schedules sync from proxy mode.** A `property.set{feed}`
  or `property.set{schedule}` from the cloud is now stored locally and served
  back by `dev_feed_get` / `dev_schedule_get`.
- **`play_sound` button and `selected_sound` number** added for camera feeders.
- **`disturbMode` restored for camera feeders.** Was removed claiming "not in
  firmware", but a proxy capture proves the cloud sends it.

## 2.0.1 — 2026-08-11

- Fixed a race condition when applying patchers to two devices at the same time:
  staged files are now isolated per device, so one download can no longer
  overwrite another's.
- `surplusControl` (Surplus Level select on feeders) now sends the paired
  `surplusStandard` value the firmware expects, and uses the real wire values
  (0/30/60/80) instead of option indices.
- The panel's select controls no longer revert to the first option on repaint
  when the entity has no explicit `option_values` (affected `flow_mode` on W7H
  fountains).
- Hall switches (~20 internal mechanism diagnostics on camera litters) are
  hidden from the panel's State card by default.

## 2.0.0 — 2026-08-10

Mostly a tidying release: no new device support, no new entities, and — apart
from the port fix below — nothing a working install will notice. The version is
2.0.0 because one option is gone and a lot of code moved.

### A remapped port is honoured now

Changing the add-on's Network mapping for `80/tcp` — to 8080, or anything else —
left every device unable to reach the server. `dev_serverinfo`'s `apiServers` is
the only thing that tells a device where we are, and it was built without a
port, so it always said 80. Reported by @strxno.

The Supervisor knows the real mapping, so the address handed out now carries the
host port, and the media bucket follows its own `9000/tcp` mapping the same way.
A port mapped to nothing is reported in the log instead of being advertised
anyway, and a remapped MQTT port is reported too — that one cannot be fixed from
here, because the firmware dials it from its own build and no response overrides
it.

An explicit `api_url` is still used exactly as written. Prefer host 80 anyway:
a device redirected by DNS dials 80 with nowhere to tell it otherwise.

### `bucket_endpoint` is an option

It existed only as a command-line flag, so nobody running the add-on could set
it. Set it when uploads have to go through a different hostname, port or
TLS-terminating proxy than the API.

### `mqtt_host` is gone

Nothing ever read that option. The broker address a device is given is derived
per request from the address it reached us on, which is what lets one instance
serve devices that see it under different addresses. Setting `mqtt_host`
validated, did nothing, and looked like a broken add-on.

Updating is safe: a value left over in your options is ignored rather than
rejected — tested on an install that had one. Delete the line when you next
edit the options, or leave it.

### Fixes

- The panel's capture listing and device-log listing read every file on the
  event loop that also serves the devices. A large capture could stall the HTTP
  server and the MQTT bridge.
- A backend error rendered in the panel as "No devices connected yet", which
  told people with working devices to go and provision one.
- The panel's WebSocket retried every two seconds forever; it now backs off, and
  survives a malformed frame.
- Nine panel endpoints answered 500 instead of 400 to a malformed request body.
- Proxy mode could leak the sockets of a replaced upstream session.
- A failed video thumbnail answered 500, which the Timeline has no fallback for,
  so the tile broke instead of showing the poster still.
- A `number` entity that declares no bounds is no longer given 0..100 and told
  to refuse anything outside it.
- An optimistic write to a BLE accessory honours the section its field lives in.
- Face photos and the go2rtc config are written off the event loop.

### Installing no longer means building

The add-on pulls a published image now — one multi-architecture package on
GHCR — instead of compiling everything on your own machine. On a Raspberry Pi
that turns a first install from many minutes of building `cryptography` into a
download. `docker-compose.yml` uses the same image, and its two site-specific
values moved to a `.env` file so they cannot be committed by accident.

### Underneath

Eleven files that had grown past what anyone reads in one sitting were split
along seams they already documented — the BLE protocol, event ingestion,
redaction, the middlewares, startup, the device payloads, the BLE relay, the
command sink, the panel. The device layer no longer imports Home Assistant's.
There is an `ARCHITECTURE.md` now, which is what the README and CONTRIBUTING
point a human at instead of the file written for AI agents.

## 1.10.0 — 2026-08-09

Two settings maps arrived, built from captures of PetKit's own app talking to a
**Purobot Ultra** and an **EverSweet Ultra AI**, and a live Purobot Max Pro 2
was watched being configured through proxy mode. Between them they settle a
handful of things this add-on had been getting wrong, and unlock about twenty
settings it was already storing with no way to reach them.

### Avoid Repeat Interval was 60x too short

The field is named `autoIntervalMin` and carries **seconds**. Picking "5min"
asked the box for a five-second interval, and "2h" for two minutes. PetKit's app
was captured writing 300 at the UI's five-minute minimum and 7200 at its
two-hour maximum, which is the whole range.

The capture is from one model. The same field exists in the older ESP32 boxes
and nobody has read its unit there, so applying this reading to them is a
decision, not an established fact — but a field with one name having one meaning
is the better bet than leaving every camera box with an interval it never asked
for. If your box holds a value from the old list it will show as a bare number
until you pick one.

### Reset N50 could pack the waste on a Purobot Ultra

That button sends `start_action: 8`. On a Purobot Ultra, a single tap of the
app's **Pack** action sends the same value — and that model has no N50 cartridge
to reset in the first place. So the button is gone there, and the code it sent is
now behind **Pack Waste**, named for what it does. **Open Sealed Door** joins it,
also that model's own hardware.

Nothing changes on the other boxes. Their Reset N50 keeps behaving exactly as
before, which on the evidence is: no reply at all.

### The litter type is no longer invented

`sandType` was seeded as `0`, and there is no `0` — the app's picker gives 1
clay/ore, 2 tofu, 3 mixed. That seed was served back to the device as the litter
it is filled with. It now stays unset until the box says otherwise, and the
panel shows the name instead of the number.

### Settings that existed with nothing to press

Every litter box gains **OK Button Under Child Lock**. A camera one also gains
**Pet Detection**, **Wander Detection**, **Toileting Detection**, **Voice
Prompt** and **Quiet Voice Prompts** — five settings this add-on has been storing
and serving to the device since the beginning, with no control for any of them —
plus **Light**, **Power Off** and **Power On**.

An EverSweet Ultra AI gains seventeen. It had a camera entity and no way to
switch the camera off: **Camera**, **Video/Photo Upload**, **Microphone**,
**Microphone Indicator Light**, **Night Vision**, **Timestamp Display**, **Pet
Tracking**, **Voice Prompt**, **Quiet Voice Prompts**, **Volume** and **Voice
Language**, along with the same two power buttons.

Its two water-treatment schedules are settable now as well — **Drain & Refill
Cycle** and **Drain & Flush Cycle** in days, with **Drain & Refill Time** and
**Drain & Flush Time** as real clocks. These four were deliberately withheld
before: their names were known from the firmware but not their encoding, and a
number entity needs a range. The capture gives it.

Power is a service of its own, not a settings write. Two fountain buttons were
removed a release ago for writing `power` as a setting to a field nothing reads;
this is the thing they were reaching for.

### Schedules are editable, and were never really being served

The panel gets a real schedule editor: clocks and weekday buttons instead of raw
JSON. It covers the screen period, both do-not-disturb periods, the camera's
shooting period, the litter box's scheduled cleaning and deodorizing times, and
a feeder's meals — time, weekdays and a portion per hopper. The raw JSON is
still there under a disclosure, and it is still the only way to edit a shape the
editor does not know.

The feeding schedule's shape came out of the firmware rather than off the wire:
`it` was an empty list in every capture, so `pk_schmg_parse_schedule` in a D4SH
`ctrl` is what names the fields. One consequence worth knowing — the unit of a
meal's time is **inferred**. Minutes since midnight is what every other schedule
on these devices uses, but nobody has watched a feeder receive one, so if your
meals land at the wrong hour that is the reason, and saying so is the fastest
way to get it fixed.

A fountain gets no Schedules card yet. Its firmware reads five of these and the
app writes them, but the reply that serves them back is still open work, and
storing a schedule this add-on cannot answer with would be the confusing half of
the feature.

It also fixes something that was invisible: **`dev_multi_config` read nothing.**
It looked like it resolved a stored value against a default, and did not — every
device was handed the same hardcoded screen period and quiet hours on every
poll, whatever it had been set to. In proxy mode that meant a period set in
PetKit's app was undone by our next reply. What the editor saves is now what the
device is answered with.

Saving also pushes the change rather than waiting for the device to ask, the way
the real cloud does. Two shapes travel that path and they are not the same one:
a period is a JSON string that wraps its own key again, and the cleaning
schedule is a plain JSON string of its array.

**Nothing schedules itself for you any more.** A litter box that had never been
given a cleaning schedule was answered with three entries — 09:45, 13:45 and
18:45, every day — so this add-on was running your box on a timetable you never
chose and could not see anywhere. It also handed out quiet hours nobody picked:
00:40–08:40 for cleaning and 22:00–06:00 for voice prompts.

An unset cleaning schedule is now empty, the way an unset feeding schedule
already was. If you had Periodic Cleaning switched on and never set the times
yourself, set them now — the editor is right there.

The periods now default to **all day**: screen period, shooting period, voice
undisturbed period, detection period. All day means "always", so it restricts
nothing and decides nothing for you. Cleaning Do Not Disturb is the one
exception and starts empty, because there "all day" would mean the box never
cleans on its own.

A word on the litter box's schedule: **one array holds both jobs**, cleaning and
deodorizing, told apart by a `type` field that every source — this one included
— had recorded as "always 0, meaning unknown". The editor shows them as two
sections and saves the whole array, so editing one cannot delete the other. An
entry with a `type` nobody has seen is shown under "Other" and left alone.

A fountain has five of these schedules and gets none of them yet: the firmware
reads them and PetKit's app writes them, but the reply that serves them back is
still open work. Storing a schedule this add-on cannot answer with would be the
confusing half of the feature.

### Under the hood

Home Assistant `time` entities are supported, for any setting that is one point
in the day. The device stores seconds since midnight; HA and the panel both show
a clock.

The protocol tables record what these captures settled: the litter box's
`start_action` values as the app's own buttons send them, the litter enum, the
three time units that live side by side in one settings block, and weekday
numbering — which starts at **Sunday**, confirmed on two models. That last one
has never mattered, because every schedule shipped here repeats on all seven
days, and it is exactly how it would have gone wrong the first time somebody
picked one day.

## 1.9.0 — 2026-08-08

### A YumShare Dual-Hopper is asked for food in the field it actually reads

Pressing Feed on a D4SH ran a feed cycle and dispensed nothing. The command was
well formed and asked for nothing: its firmware compares its own model string
against `D4SH` and, in that branch, reads only `amount1` and `amount2` — one per
hopper. The plain `amount` we sent is not looked at on that model, so both
hoppers were asked for zero and the device reported exactly that.

Two per-hopper controls come with it. **Hopper 1 Portions** and **Hopper 2
Portions** set how much each dispenses, defaulting to 1 and 1 because that is
what PetKit's own app sends for its default manual feed. **Feed Hopper 1** and
**Feed Hopper 2** dispense from one and not the other, which is what the app
does by asking the other hopper for zero rather than by calling anything
different. Plain **Feed** still uses both.

Single-hopper feeders are deliberately untouched. A D4H divides `amount` by a
constant held in its own configuration before using it, so the 10 that path has
always sent is not ten portions and is not ours to reinterpret. Nothing in the
report speaks to it — the reporter has a Dual-Hopper, which never reads that
field.

**Cancel Manual Feed** now uses `feed_realtime_cancel`, the service the firmware
has for it, naming the feed being cancelled. It used to send a zero `amount`,
which on a Dual-Hopper lands in a field the device does not read. The ESP32
feeders keep the old form: that service was read out of the embedded-Linux
binary, and the D4, D3 and Feeder Mini run different firmware.

### The Dual-Hopper's state stops disappearing on its own main channel

A D4SH publishes its state over MQTT as `property/post`, and that path went
through a normaliser carrying not one feeder field — so every hopper level, the
bowl reading and the feeding flags were dropped there while working fine inside
events. Both transports now read the same report the same way, which a test
asserts directly against the payload from the report.

Device Status no longer shows a made-up `0`. The device sends no work state at
all, and the parser was defaulting one, so the entity displayed a value that had
never been reported. The fault block reaches both paths too; it was wired into
one.

New on both D4H and D4SH, and each named for how well it is understood:

- **Hopper 1** / **Hopper 2** — has food or empty. Not a percentage: the owner
  saw 2 and 0 and never anything between them, so an unexpected value shows as
  the raw number rather than being rounded into a story.
- **Bowl Surplus** — leftover food, with no unit, because nobody can yet say
  whether its one observed reading was grams, a percentage or a count. `-1` is
  the firmware's "not measured", which it sets as a feed begins.
- **DC Voltage**, four hall switches, three infrared readings and `door`, all
  diagnostic. The last four carry the device's own words: `door` read the same
  value through the lid being opened, both hoppers pulled and the battery cover
  removed, so whatever it is, it is not the lid — and calling it one would have
  been a confident lie about somebody's hardware.

Four controls are withdrawn from these two models: Food Low, Food in Bowl, Food
Bowl Level and Battery Installed. Each reads a field this hardware does not send
— it says `food1`/`food2` where they expect `food`, and `batV` where they expect
`batteryPower` — so all four could only ever read unknown. The backup-battery
voltage is deliberately not published either: it reads 0 with no batteries
fitted, which looks like a flat battery rather than an absent one.

Reported by @dscarr10, who also captured the official app driving the feeder
through proxy mode. That capture is what made the fix a reading rather than a
guess.

## 1.8.2 — 2026-08-08

### The empty `dev_ble_device` answer goes back to omitting `list`

1.8.1 started sending `list: []` to a device with no accessories paired, on the
grounds that PetKit's own cloud does. Owners have since reported that empty
array crashing devices, so it is out again: with nothing paired the reply
carries `nextTick` and no `list` key, which is the shape that ran for months
without the complaint.

The argument 1.8.1 made was from analogy — the cloud sends the empty array 234
times in one capture, therefore it cannot be what breaks a device — and the
field beat it. What is still not known is which models are affected or why the
cloud gets away with it; that needs a capture from someone it happens to, and
until then the code says so rather than claiming more.

`nextTick` stays in both shapes and is not implicated in any of this. It is the
half of 1.8.1 that fixed something real: without it, a parent with nothing
paired was told neither what to scan for nor when to ask again.

Both transports changed together. The HTTP handler and the MQTT `data_get`
answer the same question and have drifted apart once already.

## 1.8.1 — 2026-08-08

### `dev_ble_device` now answers exactly as PetKit does

Comparing our reply against a capture of the real cloud (issue #6) turned up two
differences.

With nothing paired we sent `{"result": {}}`, where PetKit sends
`{"result": {"list": [], "nextTick": 3600}}`. Omitting `list` rested on one
firmware log line — an empty array producing `ERR:...parse item NULL`, read as a
null dereference that aborts the boot chain — and that reading did not survive
its own evidence: the same capture has PetKit answering the empty array 234
times in one session, so every unaccessorised device receives it routinely.

It was not free, either. The omission took `nextTick` with it, so a device with
nothing paired was told neither what to scan for nor when to ask again. Nobody
decided that half; it fell out of a shared empty-response helper.

The accessory MAC is canonicalised where it is stored rather than by each
caller. Both existing callers did normalise, so nothing was broken — but a third
that forgot would have put `aa:bb:cc:dd:ee:01` on the wire where the cloud sends
`aabbccddee01`, and every lookup here would have carried on working, because
those compare canonical forms. The device would have been the only thing to
notice, by never finding the accessory.

## 1.8.0 — 2026-08-08

### The API is published on port 80 now — read this before updating

An ESP32 model provisioned with any other port gets onto Wi-Fi and then fails at
the server connection, tested repeatedly across two devices by @strxno, and one
pointed here by a DNS redirect dials 80 with nowhere to tell it otherwise. The
add-on publishes on host 80, and the compose example maps `80:8080`. Inside the
container nothing moved.

The auto-detected `api_url` moves with it, which is the same change and not a
second one: left at `:8080` the add-on would advertise a port it no longer
publishes. An explicit `api_url` is still honoured verbatim, and Home Assistant
keeps a port override set in Network across updates.

**Anyone already provisioned on `:8080` has that port burnt into the device**
and needs re-provisioning, or the old mapping set back by hand in Network.

### Ask PetKit for what only PetKit knows

An accessory's pairing secret and a pet's reference photos exist in one place —
the account — and until now the only way to get either was to read it off the
hardware or retype it from the app. Two buttons now ask for them directly: one
on a device's BLE card, one on the AI / Pets tab.

The request is signed the way the firmware signs its own. T4 firmware 1.652
carries both halves of it as adjacent format strings —
`id%snonce%stimestamp%utype%s%s` hashed, `id=%s&nonce=%s&timestamp=%u&type=%s&sign=%s`
sent — so this reproduces the header rather than guessing at it. Confirmed
against the real cloud: `dev_ble_device` and `dev_device_info` both answered
200 to a request built here, eleven seconds before the device asked for the
same two and got the same answer.

Two details that are easy to get wrong. The `type` field is hashed, so `T5` and
`t5` are different requests — the device's own spelling is recorded from live
traffic and persisted, because a restart that lost it would sign the next fetch
with our lowercase codename and be refused. And PetKit answers `704` when the
credential is one we issued rather than one it knows, which the panel says in
those words instead of reporting a generic failure.

Nothing is fetched on a schedule. This runs when a button is pressed and at no
other time — the add-on does not poll PetKit, and must not start.

A pet imports under a new local id with PetKit's own id bound to it as an
alias, because that foreign id is exactly what a box still matching against
cloud-cached faces reports back. Binding it names the history already recorded
under it, retroactively. Names are in no payload a device receives, so an
imported pet arrives as `PetKit pet <id>` — click the name on its card to
change it, which was not possible here before at all.

### A litter box can finally be told about its spray

`dev_k3_device_info` had no route: it fell through to the catch-all, and a T4
asking what its Pura Air is configured as was answered `{}`, forever
(issue #17). The reply now carries what we actually know, in the field set T4
firmware 1.652 parses by name — identity, whatever readings the spray has
reported, and its settings when a real value exists. Every key in that parser is
looked up individually, so an absent one is skipped rather than read as zero;
that is what makes it safe to send only what we have and invent nothing.

`settings.k3Config` used to go out as an empty object against six keys the
firmware reads by name. It now carries them.

`relateT4` is deliberately still absent. Its name and its `%d` admit two
readings — the parent's id, or a 0/1 flag — and the wrong one lands on the
firmware's `diff ID` path.

The reboot half of that issue is not addressed.

### Bluetooth accessories, from @strxno's hardware

- **A write opens the session it needs.** Published on its own,
  `thing/service/ble` is accepted by the parent, forwarded, and does nothing.
  The same 221 frame is acknowledged with a session held open and ignored in
  silence without one, and from here those two look identical.
- **The session is held open, and hung up only on a real reading.**
  `thing/service/connect` carries a `time` field; without it the parent lets the
  radio go before the accessory has said anything worth having. We also hung up
  on ANY reply, including the short 251/252 that precedes a CTW3's run-info
  pass — which is most of why a CTW3 was so hard to get anything out of.
- **A parent is told its accessory list changed.** `dev_ble_device` answers
  `nextTick: 3600` and the parent honours it, so pairing left the device that is
  meant to scan knowing nothing for up to an hour — while the poll pushed
  `connect` for a MAC it had never been told about, which fails looking exactly
  like a wrong scan type. `ble_relay_update` is the trigger, confirmed on a T5.
- **A CTW3 answers cmd 211 over the relay**, though it is silent to a direct
  GATT client on firmware 111. The reply also settles the byte order by
  write-and-read-back: "light off" moved byte 6 and left byte 7 alone.
- **A fountain that is switched off no longer forgets its mode.** A W4, W5, W4X
  or CTW2 reports mode 0 while powered off; that is not a mode, and storing it
  cost the last real one — so switching the fountain back on silently made a
  smart-mode fountain a normal-mode one.

### Provisioning

- The Bluetooth characteristics are found by property when the expected UUIDs
  are not there, and a failure now lists what the device actually exposed
  instead of giving up quietly.
- BLUFI `0x0f` and `0x12` are decoded again, read-only. Neither decides
  anything — the PetKit keys inside custom data drive provisioning — but a
  device that fails at the BLUFI layer says so in one of them, and undecoded
  that arrived as "ignored ESP32 packet subtype 0x12".

### Also

- The patchers work on Axera ARM boards, which keep the writable boot override
  under `/opt` where Ingenic boards use `/system`. Probed rather than decided by
  codename, because D4SH and D4H ship as both.
- The bucket endpoint can be set for a standalone Docker run.

## 1.7.0 — 2026-08-03

### An ESP32 device was being provisioned onto PetKit's cloud

A T4 came up online, visible in PetKit's own app, having never once called this
add-on. The Bluetooth log said it had connected to a server, and it had — just
not to ours.

BLUFI can provision Wi-Fi by itself: set the mode, hand it the SSID and the
password, tell it to connect. This did all of that, and sent PetKit's own
document with the server address alongside as an extra. So the ESP's BLUFI
layer joined the network on its own, the firmware's handler for that document
never ran, and the device carried on with the server list it already had.

PetKit's app sends no native Wi-Fi frames at all — `PetkitBLEManager` has one
outbound call in it — and the SSID and password travel inside the same JSON as
everything else, so the firmware does the joining itself *after* reading where
to phone home. This now does the same. A device that ignores the document will
fail to join, which is loud, rather than join somebody else, which is silent.

### The log-upload guard also stops the device reporting what it recorded

`dev_upload_file_info_v2` is how a device says what it just uploaded: the file
id, the module type, the AES IV, the event it belongs to and the
pet/clean/toilet flags. Proxied, that is a running account of what happened in
somebody's home — every visit, every clip, timestamped — sent to PetKit by a
device its owner has taken off PetKit. The media itself never gets there, which
makes the metadata the whole of what they would learn.

Redaction could not cover it: that rewrites response bodies, and by the time
there is a body the request has been delivered. So it is withheld on the way
out, the same way a log upload naming our own bucket already was. Switching the
guard off proxies it again — it is a guard, not a permanent exemption.

### PetKit's own app, as a source

The provisioning payload and the CTW3 settings block were both settled by
decompiling PetKit's Android app (13.8.1, `com.petkit.android`). Nothing from it
is in this repo — only what the protocol is.

- **`locale` is a time ZONE name, not a language.** The app fills it with
  `TimeZone.getDefault().getID()` — `Europe/Amsterdam`, `America/New_York` —
  right beside the numeric offset, and a captured D4 signup body echoes exactly
  that back. This sent `navigator.language`, so devices were being told their
  zone was called "en-US".
- **The CTW3 settings block is twelve bytes, in the order this already read
  it.** 1.6.0 reordered three of them for the write, following a third-party
  capture, and that was wrong: the app writes lamp switch, brightness,
  do-not-disturb, child lock at bytes 6-9, exactly as the status tail reads.
  Bytes 10 and 11 are two more switches nobody had named — the smart and
  battery inductive sensors — and they are decoded and restated now.
- **Filter reset carries no payload.** The app sends cmd 222 empty; 1.6.1 sent
  a single zero byte.
- **Choosing a flow mode sends power on and pump un-paused**, both fixed at 1.
  1.6.0 derived the pause byte from the mode, which the app does not do.
- **The join report now names what went wrong.** Its ten states come from the
  app's own per-state log lines, including the four failures it had none of:
  a wrong Wi-Fi password used to render as "state 3" and the panel kept polling
  for another twenty-four seconds. State **9 is "connecting to MQTT"** and
  **10 is "online"** — an ESP32 device cannot reach either against this add-on,
  because the TLS bypass it would need has no ESP32 patcher, so it settles on
  the HTTP heartbeat. Stopping at 7 is therefore not a failure.
- The transport split is confirmed to be by model, and it is the same list this
  already calls next-gen: T5, D4SH, D4H, T6, T7, T7 Lite and W7H take PetKit's
  own GATT profile, everything else BLUFI. The JSON document is identical on
  both; only the framing differs.

### Camera feeders had no stream URL, and no patchers either

A D4H or D4SH reports its LAN address in the same free-form string a litter box
does, and the feeder parser was the one that dropped it. Nothing downstream said
so: go2rtc quietly skips a device with no address, and the Patchers tab reports
the whole device as unsupported. Found and fixed by **@nklmilojevic** (PR #12),
confirmed on a D4H.

The extraction now lives in one place for all three parsers — the litter one
knew only the flat key, the MQTT one only the string — and it checks what it
matched. The old pattern accepted `....` as readily as an address, and this
value becomes a go2rtc source and an SSH target.

### A device is told back the timezone it reported

Its signup body carries `timezone` and `locale`, and both were read off the wire
and dropped, so the reply came back with the SERVER's offset and an empty
locale. A device that had just said it was at -4.0 was answered 2.0. The device
is the authority on where it is; a manual override still wins over both.

### The panel can tell you when you are looking at an old copy of it

A 1.6.1 install reported a Bluetooth failure whose log was, word for word, the
output from before the fix — the browser was still running the previous
`app.js`. The server was fine. Nothing anywhere said so, and the only way to
establish it was to compare log strings against the source.

Assets are already versioned by a hash of their content, which defeats a stale
asset. It cannot defeat a stale *document*: `?v=<hash>` only reaches the
browser inside the markup that carries it, so a cached index asks for the old
asset URL and every cache answers it correctly. The index now says `no-cache`
itself instead of getting the header from a match on its path — behind Home
Assistant Ingress the panel is mounted under an opaque prefix, and how that
request arrives was never ours to decide.

And the page now knows which build it is. The stamp travels in the document,
`/api/info` answers the same value live, and a difference between them can only
mean the page is old — so the panel says so, at the top, with a reload button.
The version in **Setup** does not answer this: it comes from the server, so a
fresh server behind a stale page reports the new number while running the old
code.

## 1.6.1 — 2026-08-03

Bluetooth provisioning, from three device reports. The short version: the panel
was writing in one dialect and reading in another, and where a device did
answer, the answer was thrown away.

### Which way a device wants to be written to is now asked

A Purobot Ultra takes a framed envelope — `FA FC FD 46 | type | seq | len |
json | crc16 | FB` — and ignores anything else. A YumShare Solo takes bare JSON
with response, ignores a framed write in silence, and drops the first write
after a connect. The two are mirror images, so no single hardcoded direction
could ever serve both.

The panel now probes with `key 110`, uses whichever framing the device answered
in, and runs the real handshake: credentials, then the device's own join
report, rather than a fixed wait. Contributed by **@nklmilojevic**, verified on
a D4H (fw 867), on top of the protocol **@strxno** reverse-engineered and
verified on a T6 (fw 951). Both models are confirmed working.

Both join states count as joined: the T6 goes `0 → 1 → 6 → 10` and never
reports 7, the D4H stops at 7. Waiting on either alone hangs on half the
models.

### A Pura Max was answering, and was told it had not

A T4 replied three times, the log printed `type 1 subtype 0x13`, and the panel
said the device never answered. `0x13` is BLUFI's **custom data** — the channel
PetKit's own document travels on, the one this sends the credentials over — and
the only replies being read were BLUFI's Wi-Fi report and its error report. The
device was answering in PetKit's protocol, inside BLUFI, and it was discarded.

Custom data is decoded now, reassembled across fragments (BLUFI splits anything
past its chunk size, and a fragment is not JSON on its own), and provisioning
counts as done on either protocol's confirmation.

### Smaller

- A device that accepts the credentials but does not report joining within 25
  seconds says so, with its last known state. It used to return success with
  nothing in the log at all — the one habit 1.5.0 set out to break.
- The join report is logged as it changes, so the log shows progress rather
  than one line at the end.
- Notifications are read from their own offset within the underlying buffer.
  Reading the buffer whole works in Chrome today and is the kind of thing that
  stops working on one platform with nothing to see.
- The credentials now carry `hide`, `ipServers` and the timezone as the
  one-decimal string, matching the only payload confirmed to provision a
  device.
- The provisioning decoders have real tests: the frames from all three reports,
  run through the actual panel code in node. Skipped where node is absent.

### Two feeder details, from a capture of the real cloud

Both from **@cipheredsyntax** (PR #10), taken off PetKit's own servers talking
to a Fresh Element Solo:

- **A feed's id carries its number twice** — `r_20260802_882_882-1` — where
  this sent it once. That shape came from localkit's reimplementation; two
  independent captures agreeing outrank it.
- **A settings write carries no `type` key.** It is inert — the firmware reads
  `payload` and nothing else — but a body shaped like the cloud's is one a
  capture of ours can be compared against.

The rest of that report — a feeder sending its identity in the POST body, and
the heartbeat's `msgType` numbers being wrong — was found independently and
fixed in 1.5.0 and earlier, in both cases more broadly than the report needed:
identity is resolved from the body for every endpoint rather than signup alone,
and the `msgType` values come from the firmware's own three-way branch, read in
two different binaries, rather than being special-cased per family.

### Still true, and worth saying plainly

The bytes this sends an Ingenic device were never the regression. They are
identical in 1.4.0 and 1.6.0 — same document, same chunking, same write. What
1.4.0 did was print "provisioned" without looking at the reply; 1.5.0 started
telling the truth and 1.5.1 fixed the model detection it had broken. This
release is the first that reads what the device says back.

## 1.6.0 — 2026-08-02

### Every Bluetooth write this has ever sent was malformed

The frame that carries a command to a fountain announces its own payload length
in two bytes, low half first. This wrote one. Everything after it was therefore
shifted by one, and the accessory read the first byte of the payload as the
high half of the length: a mode change claimed four bytes and delivered three
and a trailer, and a settings change claimed **780 bytes** and was still being
waited for when the session closed.

Both fail in silence — there is no error, the frame is simply never acted on —
which is why "a settings write cannot be verified" has been in the notes here
since the write path was added. It could not have worked.

Found by comparing this against [aavdberg/ha-petkit](https://github.com/aavdberg/ha-petkit),
which reaches these fountains straight from Home Assistant rather than through
a relay and has therefore had every one of its command layouts exercised on
real hardware. Three sources agree on the eight-byte header, including this
project's own frame *reader*, which has always expected one — so the encoder
and the decoder here were written to two different specifications and nobody
noticed, because nothing ever round-tripped one.

With the length fixed, the mode frame drops the leading zero it used to carry
— that zero was the missing length byte, compensated for in the wrong place —
and becomes byte-identical to the one ha-petkit sends.

### Fountain controls that did the wrong thing when they worked at all

- **Picking a flow mode switched the pump off.** The frame carries power, pause
  and mode together, so it was rebuilt from the last reading — and a CTW3
  reports power 0 in the sleep half of its smart cycle. Choosing a mode now
  states that the pump should run, because that is what choosing a mode means.
- **A mode of 0 was believed.** Same sleep phase, same report: it is not a mode
  and it is not "off", it is the fountain resting between runs. Latched, it
  turned the next touch of the power switch into "off, in no mode". It is
  discarded now and the last real mode stands.
- **Switching a fountain off left it marked as pumping.** The pause byte is
  forced to 0 when the power is.
- **The settings block was written with invented bytes.** Two constants at the
  front were the smart-cycle times one captured frame happened to carry,
  mistaken for structure, and one byte near the end was a value that frame does
  not have. It is rebuilt from the reading now, and the smart-cycle times are
  yours to set.
- **The flow modes are called Normal and Smart**, as PetKit's app calls them
  and as both reference projects do. They were "continuous" and "intermittent"
  — accurate about the pump, matching nothing you can compare against. An
  automation that names the old labels needs updating.

### Where the two projects disagree, the code says so

Three bytes of the CTW3 settings block are read one way here and the other way
by ha-petkit. This reads them from a real status frame, where they are coherent
as light / brightness / do-not-disturb; ha-petkit reads the same positions in a
capture of PetKit's own app writing, where they are do-not-disturb / light /
brightness. Neither observed the other's direction, and nothing says a status
echo is byte-identical to a write.

So the status is decoded the way the status frame reads, the write goes out the
way the write capture reads, and the disagreement is written down where the
bytes are rather than resolved by preference. If a CTW3 owner finds the Light
switch turning do-not-disturb on, that is the note to read.

### Fountains gained what they were already reporting

- **CTW3**: child lock, both smart-cycle times, a module status byte, and a
  power source that says "mains" instead of `2`. An older firmware that sends a
  26-byte status is read rather than dropped — this demanded 30.
- **W4 / W5 / CTW2**: today's pump runtime and both smart-cycle times, and the
  settings frame is decoded at all now, which is where the light, its
  brightness, both schedules and the child lock live.
- **A filter reset** on both families, as a button. It carries nothing built
  from state, so it is the one write that works on an accessory that has never
  reported.
- A status frame too short to be one is dropped whole on the W5 family too. It
  used to emit every field whose offset happened to fit, which turned a
  one-byte acknowledgement into a confident "the pump is on".

### Controls for the W4 / W5 / CTW2 fountains — untested

They had five entities, all read-only. They now have power, mode, light,
brightness, do-not-disturb, child lock, both smart-cycle times and the filter
reset. **Nobody involved owns one.** The layouts come from two independent
sources that agree, and that is all that can be said for them; a settings write
is refused until the fountain has sent a settings frame, rather than guessed
from defaults that would erase both schedules.

`w5_power` became a switch, having been a read-only sensor. If you are running
one, the old `binary_sensor` entity is orphaned and the switch replaces it.

## 1.5.1 — 2026-08-02

### Bluetooth provisioning worked again, on the models 1.5.0 had not broken

1.5.0 taught the Provision tab to recognise BLUFI as well as PetKit's own
protocol, and picked between them by asking the device to list its Bluetooth
services. That list turns out not to be the same thing as what a device hands
over when asked for a service by name: a YumShare Dual-Hopper that opens
PetKit's `0xAAA0` on request does not appear in it, so the tab decided it did
not recognise the feeder and stopped.

Reported by an owner who paired the same device from the hosted provisioning
page minutes later — that page still runs the older code, which asked by name.
Two pages, one device, one difference; without that comparison this would have
read as a broken feeder.

Both services are asked for by name now. The listing survives in one place,
describing a device that answered to neither, where being incomplete costs
nothing.

### Two places pointed at tabs that do not exist

The provisioning log told anyone who selected a Bluetooth-only accessory to
pair it under "Setup", and the capture toggle was described as living under
"Setup → Live settings". Neither exists: accessories pair from **Devices**, on
the panel of the litter box or feeder that relays for them, and the capture
toggle is under **Setup → Settings**.

## 1.5.0 — 2026-08-02

### Some models could never register at all

A Feeder D4 sends its id and serial in the body of its signup request, not in
the header every other model uses. Nothing here looked at the body, so the
device was answered "missing device id" and stopped there — and the endpoint
that hands out MQTT credentials answered **200 with nothing in it**, which is
worse, because there is no error to see. The device simply never appeared.

The body is a third place identity can come from now, after the header and the
query string. This is one report's evidence (thank you), but it is not one
model's bug: about eighteen endpoints resolve a device the same way.

### Bluetooth provisioning on the ESP32 models

The Provision tab spoke one protocol and assumed every PetKit device spoke it.
The ESP32 models do not: a D4 and a T4 carry **BLUFI**, Espressif's own
provisioning profile, and expose nothing at the address the panel was looking
for. Selecting one produced a Bluetooth error about a missing GATT service.

The panel now asks the device which of the two it speaks and uses that one. The
Wi-Fi credentials, the server address and the timezone are the same either way.

Two related things that were wrong for every model:

- **"Provisioned" meant "the write returned".** It was printed whether or not
  the device had understood a word, and the Bluetooth link was cut a second and
  a half later — before a slower reply could arrive. It now means the device
  answered, and says plainly when it did not.
- **The device chooser offered accessories.** A W5, a CTW3 or a Pura Air would
  appear in the list and then fail with a raw error. They have no Wi-Fi to
  configure; the panel says so and points at where they are actually paired.

Feeder Mini and its generation have no Bluetooth setup at all — those still
need a DNS redirect, and the panel names that too instead of failing silently.

### The EverSweet Max Cordless

A CTW3 owner mapped their fountain's whole protocol and sent it in, which is
the only reason any of this exists. It is supported now: tanks, pump, battery,
filter, drinking detection, faults — and its controls, which is the first time
any Bluetooth accessory here could be *set* rather than only read.

Power, working, flow mode, light, brightness, do-not-disturb and both timers.
Two caveats worth knowing: a setting can only be changed once the fountain has
reported at least once, because the device takes its settings as one block and
the rest of it has to be read before one part of it can be written; and the
number the relay is told to scan for is **24** for this model, not the 14 that
1.4.0 guessed.

### A Bluetooth accessory is a device in the panel now

It was three cells in its parent's card: type, address, unpair. Everything the
last two releases added to it — the decoded readings, twenty-one entities, the
controls — existed only in Home Assistant.

It gets its own panel in **Devices**, next to the device that relays for it,
with its state and its controls. Not a copy of a device panel: there are no
HTTP or MQTT counters, no command queue, no patchers. An accessory has no
network of its own, so every one of those numbers would be a zero pretending to
be a reading. What it does have is a **BLE** badge instead of MQTT-or-heartbeat,
a line saying which device relays for it, and — at last — when it last said
anything, which was previously not recorded anywhere at all.

Its controls work from the panel too, not just from Home Assistant, and there
is a **Read now** button: an accessory speaks only when its parent is told to
open a Bluetooth session, which otherwise happens on a timer up to four minutes
away — no way to answer "did that pairing work" except to wait. Where the scan
type is still a guess, the panel now says so on the accessory itself rather
than keeping it in a field nobody reads.

### Accessories were never being asked to report

An accessory only speaks when its parent is told to open a Bluetooth session,
and the only thing that ever told it was the arrival of a status report from
the parent itself. A feeder does not send those. So a fountain relayed by a
feeder was polled zero times, for ever, while looking perfectly paired.

There is a timer now, which is what the real cloud uses. The session is also
closed once the reading is in, instead of being left open indefinitely, and a
Pura Air is no longer asked to open one at all — it is not reachable that way
and never was.

## 1.4.0 — 2026-08-02

### Commands sent over HTTP never arrived

A device that is not on MQTT gets its commands in the answer to its heartbeat
poll. Each one is tagged with a `msgType` telling the firmware what kind of
message it is — and four of the five numbers we used were not numbers the
firmware knows. It logs `error msgType` and discards the message: no reply, no
error, nothing this end can see. The queue drains, the add-on reports the
command delivered, and the device does nothing.

Only "start" was right, by coincidence. **Every settings change, every manual
feed and every connect sent to a device without an MQTT session was thrown
away.** They are the three real values now (0, 1 and 2), read out of two
different models' firmware to be sure it is not one device's quirk.

Two commands answered in the same poll also collided: the device drops a
message whose timestamp is not newer than the last one it ran, so only the
first of a batch was executed. They are spaced now.

This affects every model, not just the fountain.

### The EverSweet Ultra AI had its tanks the wrong way round

The tray and the waste tank were swapped. "Waste Tank Full" was the drinking
tray being full; "Drinking Tray Installed" was the waste tank being seated. An
owner reported this and was told the firmware said otherwise — it does not. The
field is filled by a function the firmware itself calls "get water tray full
state", which is as direct as evidence gets.

Four entities are renamed as a result. **The old ones will stop updating and can
be deleted from Home Assistant:** Waste Tank Full, Waste Tank Installed,
Drinking Tray Installed and Drinking Tray State. What replaces them is Tray
Full, Tray Installed, Waste Tank Installed and Waste Tank State. Transfer Pump
is now Refill Pump, which is what the firmware calls it.

### Flush, Refill and Water Change

The W7H can be told to run its water cycles. It had no buttons at all, because
the values its `start` service takes were unknown; they are now read out of the
firmware, which accepts exactly twenty of them and silently ignores everything
else. Flush and Water Change name themselves in the firmware. Refill is on the
accepted list but not named there, so if one of the three turns out to do
something else, it is that one.

Deep clean is deliberately absent: the cycle exists, but nothing ties it to an
accepted value, and it is the one that needs somebody standing there with a
kettle of boiling water.

### The fountain stops borrowing a litter box's vocabulary

A refill showed up in the timeline as "Odor removal", a flush as "Dumping". The
work-mode names are per device family and the fountain was being read out of
the litter table. It has its own now.

Five more faults are spelled out — clean and waste tank missing, clean tank low,
waste tank full, heater missing — and a fault that arrives as an event reads the
same as the same fault arriving in a status report, instead of showing the
device's abbreviation.

The W7H also gets its Work, Drinking and Error event entities, which are what
automations trigger on. Until now its events were published to entities it had
never announced, so nothing fired.

### Which fountains can actually connect

Only the EverSweet Ultra AI. The EverSweet, EverSweet 3 Pro, Solo 2 and Max
Cordless have no Wi-Fi at all — they pair over Bluetooth to a litter box or a
feeder, which relays for them. They were listed here as network devices because
PetKit's cloud describes them that way, and from the account side a relayed
fountain looks exactly like a connected one.

The add-on knows which ones those are now: a model with no radio that somehow
registers over the network is logged as the anomaly it is, rather than quietly
getting an entity list nothing can fill. The Pura Air spray is marked the same
way. Nothing changes for a fountain you already have paired through a box.

All four can now be paired, not just the W5 — they share one Bluetooth protocol,
so the same entities and the same frame decoding cover them. One number in that
pairing is a guess: what the relay is told to scan for. Only the W5's was read
off a real exchange, and the rest reuse it. If one of them stays silent, there
is a **Scan type** field under Advanced to try another value in; it is the kind
of thing only somebody holding the hardware can settle.

### Under the hood

The W7H is separated from the Bluetooth EverSweets throughout. It shares a
category with them because it is a fountain, but almost none of its protocol:
two tanks, a lift valve, ten hall switches, a camera and an NPU against a pump
and a filter. Every table read out of its firmware is now keyed on that model
alone, so a W4 or W5 can never be answered in a vocabulary describing hardware
it does not have.

## 1.3.0 — 2026-08-01

### The EverSweet Ultra AI can be patched

The MQTT TLS bypass and Local Storage patches now work on the W7H — the first
ARM device. Previously only the Ingenic MIPS models (T5, T6, T7, D4H, D4SH)
could be patched; the W7H showed "no arm variant yet" on every card.

The patchers detect the device's CPU from the binary they download rather than
from a static table, so a device the table has never heard of still gets the
right patch — and one the table has wrong (such as a hypothetical ARM
generation of an existing codename) is refused instead of silently mis-patched.
`DEVICE_CPU_ARCH` and the panel's architecture gate are removed; the binary
itself is the authority now.

ARM patch points were contributed by an external reverse engineer and verified
against the W7H 456 firmware image in the test suite. The MQTT stub is an
8-byte Thumb sequence that clears the TLS verification flags and returns
success, mirroring the 16-byte MIPS stub. The cloud patcher finds isCClassIP
by its unique ITE instruction tail and the five CONNECT_TO guards by the
CURLOPT constant they load, distinguishing them from two structurally similar
sites that must not be touched.

## 1.2.0 — 2026-08-01

### The YumShare Dual-Hopper can be patched again

Applying the MQTT patch to a D4SH failed outright with "Cannot find
mbedtls_x509_crt_verify_with_profile". The symbol was there and was found — the
patcher then threw the answer away, because it checked the first four
instructions against a copy taken from a Purobot Ultra. Those instructions carry
an offset that differs in every binary, so the check could only ever pass on the
one model it was recorded from. It now trusts the symbol, and the fallback for
a binary without one matches the *shape* of a function entry rather than one
build's bytes.

The Local Storage patch had the same fault in a quieter form: it expected an
instruction to be the last one in its function, which is where the compiler put
it on a Purobot and not on a Dual-Hopper. It now looks through the whole
function.

Both are fixed against real firmware rather than reasoning — T5, T6 and D4SH
images are now part of the test suite (`pytest --firmware`), so a patcher that
works on one model and not another fails here instead of on your device.

### The panel says which version is running

New row at the top of **Setup → Connection**. This exists because there was no
way to answer "did the update actually take effect?" — an owner updated, saw
the old entities, and neither of us could tell a stale build from a bug. The
number is now on screen.

### Fountain events

- **Refill done** (`add_water_over`) is a real event. A live EverSweet Ultra AI
  sends it a second after it starts drinking-detection; with no entry for it the
  timeline said `add_water_over (other)`.
- **Work started** was filed as something only litter boxes send. Fountains send
  it too.

### The AI detections moved

Pet, drink and vomit detection now sit on the **AI / Pets** tab beside the
recognition toggle, instead of among Controls with the heater and the flush
cycle. They decide whether a whole class of event is raised at all, which is
what the AI card is about. Vomit detection also gained a description.

Feeders with a camera but no on-device AI (D4H, D4SH) keep their pet-detection
switch where it was — they have no AI card for it to move to.

### Add-ons are called Apps now

Home Assistant renamed them in the interface, so the README, the documentation
and the panel say "app" where they mean the thing you installed. If your menu
still says *Settings → Add-ons*, you are on an older release and everything
works the same; the install steps note both. The word "add-on" survives
everywhere it is still correct — `ha addons`, the Supervisor API, this
repository's own layout.

## 1.1.0 — 2026-08-01

### The EverSweet Ultra AI (W7H) reports what it actually sends

Its entities were borrowed from PetKit's cloud API, which describes a different
generation of fountain. The ones that mattered read unknown forever while the
device was reporting a full mechanism nobody was looking at.

- **New:** waste and clean water tanks, drinking tray, waste lock, heater,
  circulation and transfer pumps, refill, flush and disinfect cycles, the lift
  valve, and the ten hall switches behind them. Plus Last Drink, Last Pet
  Detected and Reboot Reason.
- **Faults are spelled out.** "Tray full" rather than `taryF`.
- **Removed, because this hardware has none of it:** filter level, filter days,
  battery, low battery, replace filter, water lack, pet detected, drink times.
  Also the pause and resume buttons — `power` is not a command this firmware
  answers, so they wrote a field nothing reads and reported success. Delete them
  from Home Assistant if they linger.
- **Drink Times became Last Drink.** The device reports the *time* of the last
  drink, not a count, so the old sensor would have shown a ten-digit number.
- A W7H no longer reports a Device Status of 0. It never sends one, and 0 is a
  real mode — the same defaulting that once had an idle litter box calling
  itself busy.
- New switches for settings its firmware really accepts: drink and vomit
  detection, auto flush, auto water change, the three status lights, the WiFi
  light, and quiet modes for refill and water-level alerts.
- `drink_start` and `pet_discern` are recognised on fountains instead of being
  filed as unknown events, and a detection that recognised nobody is no longer
  recorded as a match on a pet.

### Everything else

- **Provisioning over HTTP said the wrong thing.** On a plain-HTTP page it
  reported that your browser could not provision — on Chrome, where the real
  and fixable problem was the page not being HTTPS. It now says so, the warning
  is coloured like a warning instead of a plain card, and the form is visibly
  switched off while it cannot be used.
- Litter boxes with a camera (T5/T6/T7) gained their six hall switches as
  diagnostics, which is how you tell where a stalled mechanism stopped.

## 1.0.1 — 2026-07-31

- The web panel adds itself to Home Assistant's sidebar on first start. It is
  not something an add-on can declare, and a fresh install hid the panel that is
  its whole interface. Done once — if you take it out of the sidebar, it stays
  out.
- Say that the MQTT broker needs configuring. With the Mosquitto add-on there is
  nothing to do; with any other broker you must set `ha_mqtt_host`, and skipping
  it produced no error at all — the device worked, the panel worked, and Home
  Assistant showed no entities. The add-on now warns.
- **Standalone only:** the device was told to upload its photos and video to
  `https://localhost:9000`, which on the device is the device. The address is
  derived from `api_url` now. Add-on installs were never affected — the
  Supervisor supplies a host address there.

## 1.0.0 — 2026-07-31

Initial release.

What it does, which models are actually verified, and the rough edges worth
knowing before you trust it are in the [README](../README.md) and
[DOCS.md](DOCS.md).
