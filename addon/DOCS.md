# LocalPaw

Local cloud replacement for PetKit devices, packaged as a Home Assistant app.
Your PetKit litter boxes, feeders, fountains and Bluetooth accessories talk to this app
instead of PetKit's servers; entities appear in Home Assistant via MQTT
discovery. Nothing leaves your network.

```
PetKit device ──HTTP───► LocalPaw ──MQTT discovery──► Home Assistant
              ──MQTT──►  embedded broker ──bridge──►
              ──HTTPS─►  media bucket ──decrypt/remux──► /media/petkit
```

## Requirements

- A broker for the **MQTT** integration, so entities can be published. With the
  Mosquitto app the credentials come from the Supervisor and there is nothing
  to configure. With any other broker — one on your LAN, or in another
  container — **set `ha_mqtt_host` in Options**, plus `ha_mqtt_user` and
  `ha_mqtt_pass` if it needs them. Nothing warns you if you skip this: the
  device side works, the panel works, and Home Assistant simply never sees a
  single entity.
- A way to point the device at this app. BLE provisioning works on every
  model; ESP32 models can also be redirected by DNS. See the repository README.

## Installation

1. **Settings → Apps → Install app → ⋮ → Repositories**, add this repository's URL,
   then install **LocalPaw**. (Older Home Assistant releases call the same
   place *Settings → Add-ons → Add-on Store*.)
2. Configure the options (below) and start it.
3. Redirect your device to the app, then power-cycle it. It registers itself
   and its entities show up in Home Assistant.

## Options

| Option | Default | Description |
|--------|---------|-------------|
| `api_url` | *(empty = auto)* | URL the device is told to use for the HTTP API. **Leave empty to auto-detect the HA host's LAN IP** (recommended — embedded PetKit devices can't resolve mDNS `.local`). Override only for a specific address/port, e.g. `http://<ha-host-ip>/6/`. A `.local` value is ignored in favour of the detected IP. |
| `bucket_endpoint` | *(empty)* | Where devices upload photos and video. Empty derives it from the host IP and the port `9000/tcp` is published on. Set it when uploads must go through a different hostname, port or TLS-terminating proxy. |
| `ha_mqtt_host` | *(empty)* | **Your Home Assistant MQTT broker**, so entities can be published to HA. Auto-detected if you run the Mosquitto app; otherwise set it (an external broker's hostname or IP). Leave empty to skip HA publishing entirely — the device side still works. |
| `ha_mqtt_port` | `1883` | HA MQTT broker port. |
| `ha_mqtt_user` / `ha_mqtt_pass` | *(empty)* | HA MQTT broker credentials (leave empty for anonymous). |
| `log_level` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. |
| `offline_timeout` | `180` | Seconds without contact before a device is shown unavailable. |
| `mqtt_tls` | `true` | Add a TLS listener to the device-facing broker (self-signed, generated on first start). |
| `mqtt_tls_port` | `443` | Port for that listener. Change this and the matching port mapping together if your device dials a different one. |
| `mqtt_strict_auth` | `false` | Enforce the Aliyun HMAC signature. Off by default so a signature nuance cannot lock a device out. |
| `panel_auth` | `off` | `token` makes the web panel and its API require a sign-in; `off` changes nothing. See *Panel sign-in* below. Not settable from the panel itself, on purpose. |
| `panel_token` | *(empty)* | The token, at least 24 characters. With `panel_auth: token` and no valid token the panel answers 503 (the devices keep working). |
| `ble_proxy_host` | *(empty)* | The address of an ESPHome **Bluetooth proxy** near your fountain or purifier. Set it to read an accessory directly, without a PetKit device relaying for it. See *Bluetooth accessories*. |
| `ble_proxy_port` | `6053` | The ESPHome API port of that proxy. |
| `ble_proxy_key` | *(empty)* | The `api: encryption: key:` of the proxy's ESPHome configuration. Leave empty if it has none. |
| `ble_extra_proxies` | *(none)* | More proxies, each with `host`, optionally `port`, `key` and `password`. Use them when one proxy has too few free connection slots or cannot hear every accessory. See *Several proxies*. |
| `petlibro_enabled` | `false` | **Experimental.** Run a second, separate MQTT broker for Petlibro devices. See *Petlibro devices*. |
| `petlibro_port` | `18830` | The port of that broker inside the add-on. Map the same number under Network. It must not be one LocalPaw already uses (1883, 443, 80, 9000, 8099, 8554): if it is, Petlibro is not started and the log says why, so PetKit is never disturbed. |
| `petlibro_timezone` | *(empty)* | The IANA time zone (for example `Europe/Lisbon`) Petlibro devices set their clocks to. Empty uses Home Assistant's own time zone (read from the Supervisor), then the container's `TZ`, then UTC. The log names which one was used. |
| `petlibro_use_ha_broker` | `false` | **Existing-broker mode.** The Petlibro devices already reach the broker Home Assistant uses (Mosquitto): LocalPaw joins it as a client instead of running its own. No port to map, no router redirect. See *Joining a broker you already run*. |
| `petlibro_broker_host` | *(empty)* | The same, for any other broker you run. Empty means LocalPaw runs its own. With `petlibro_broker_port` (1883), `petlibro_broker_username`, `petlibro_broker_password` and `petlibro_broker_tls`. |
| `ble_proxy_password` | *(empty)* | Only for an old proxy that uses an API password instead of an encryption key. |
| `ble_proxy_listen` | `false` | Let LocalPaw listen for advertisements on the proxy. **Turn on only for a proxy Home Assistant does not use.** An ESPHome proxy answers one client, the one that last asked it to listen, and Home Assistant is that client on every proxy it uses: listening takes the proxy from Home Assistant and drops its Bluetooth connections, and a connection LocalPaw opens through a proxy Home Assistant holds is answered to Home Assistant, so it times out. Off, LocalPaw connects without listening and cannot scan (add the accessory by its address). |
| `esp32_aliyun_mqtt_host` | `false` | Tell ESP32 devices to reach the broker as `<productKey>.iot-as-mqtt.eu-central-1.aliyuncs.com` instead of the API host. This needs your DNS to resolve that name to this host and a trusted certificate that covers it; otherwise leave it disabled. It has no effect while proxy mode is on. Linux models are unaffected. |

Fresh Element Gemini D4S firmware 1.198 was tested with the default
`mqtt_tls: true`. It uses HTTP heartbeats for state and commands; no device MQTT
session was observed. A one-portion command to hopper 1 dispensed food, but
the completion event reported zero in both `real_amount` fields. Treat reported
dispense quantities as unverified on this model. Disabling `mqtt_tls` caused a
signup loop after one restart, so leave it enabled.

Payload capture and proxy mode are **not** options here. Both are things you turn on
while watching a device, so they live in the panel's **Settings** (**Cloud proxy** and **Diagnostics**), take
effect immediately, and persist to `/data/settings_overrides.json`.

## Ports

| Container port | Default host port | Purpose |
|------|------|---------|
| `80` | `80` | Device HTTP API. ESP32 models want it here: a T4 provisioned with `:8080` reaches Wi-Fi and then fails to connect to the server, and one redirected by DNS dials 80 with nowhere to tell it otherwise. |
| `443` | `443` | Device MQTT over TLS. |
| `1883` | *(unmapped)* | Plain MQTT listener, internal to this app. Map it only if a device connects in plaintext. |
| `18830` | *(unmapped)* | The Petlibro broker, plain MQTT (experimental, needs `petlibro_enabled`). Map a host port, then redirect the device's traffic to it. Never expose it to the internet. |
| `9000` | `9000` | Media upload bucket the device PUTs photos and videos to. |
| `8099` | *(unmapped)* | The web panel over plain HTTP, **no authentication**. Ingress proxies this internally. |
| `8554` | *(unmapped)* | Camera RTSP from the bundled go2rtc. Home Assistant reaches it over the internal network, so map it only to watch the stream from elsewhere on the LAN — and note 8554 clashes with the go2rtc app. |

Remapping a port is honoured where it can be: the host port `80/tcp` is
published on goes into the address devices are handed, and the same for the
bucket on `9000/tcp`. Two cannot follow. A device redirected by DNS dials port
80 with nothing to tell it otherwise, and the MQTT port comes from the
firmware's own build — so leave `80` and `443` alone unless you know which of
your devices is provisioned with what.

**MQTT port coexistence:** the device-facing broker is a *separate* broker from
Home Assistant's. Its plain listener is unmapped by default, so it cannot clash
with the Mosquitto app.

**The panel is unauthenticated on port 8099 unless you set `panel_auth: token`.** The sidebar entry goes through
Ingress and is authenticated by Home Assistant; port 8099 is the same
application without that check, which is why it is unmapped by default. Map it
only if you want to `curl` the JSON API while debugging.

### Panel sign-in

Set `panel_auth: token` and a `panel_token` of at least 24 characters (use a password manager). Then:

- the sidebar entry keeps working with no extra step: Home Assistant already signed you in, and requests that
  arrive from its Ingress proxy are trusted;
- anything else, including port 8099 if you mapped it, needs the token: a browser shows a sign-in page and keeps
  a 7-day session; scripts send `Authorization: Bearer <token>`;
- changing the token signs every browser out;
- five wrong tries from one address block it for five minutes.

The device API (80), the media bucket (9000) and the device broker are not affected, because devices cannot sign
in. Outside the add-on, run with `--panel-auth token` and set `LOCALPAW_PANEL_TOKEN` in the environment (never on
the command line).

Web Bluetooth provisioning needs a secure context. This app deliberately does
not manufacture one for you with a second, self-signed HTTPS port — that would
publish the whole API to the LAN again. Provisioning needs Home Assistant served
over HTTPS with a certificate your browser trusts. A localhost proxy on the
computer with Bluetooth also counts as a secure context. The Add device wizard (and Settings, Bluetooth set-up)
explains this when Home Assistant is served over plain HTTP.

Port 9000 likewise accepts uploads without authentication — it stands in for
Aliyun OSS, whose credentials this app issues to the device itself.

## Networking

The device must resolve `api_url` to this app.

**BLE provisioning works on every model** and is the most reliable route — see
below.

**ESP32 models** (T3/T4/D3/D4/D4S, Feeder, Feeder Mini) can also be redirected
by DNS, because they talk plain HTTP. The BLE-only EverSweet fountains are not on that
list and never will be: they have no network of their own, so there is no name
to redirect (see the README's supported-devices table). The EverSweet Ultra AI
does have Wi-Fi, and is a Linux model — see below. There is no one name to point here: like the Linux
models, they are given their API server during Bluetooth setup, so it is
whichever of PetKit's regional servers the app handed that device. Find it in
your DNS server's query log, or redirect every PetKit domain. The device dials
**port 80** and cannot be told otherwise, so the API has to be reachable there.

Redirecting a name redirects it for this app too, so **proxy mode then
reaches itself instead of the cloud**. It notices and stops forwarding rather
than serving you its own reply labelled as PetKit's. To use proxy mode on such a
network, set *DNS for upstream lookups* in Setup to a resolver that still answers
truthfully — that setting is used for finding the upstream server and nothing
else.

**Linux models** (T5/T6/T7/D4H/D4SH/W7H) enforce HTTPS, so a DNS override alone
will not do; use BLE provisioning, which sidesteps HTTPS entirely. They also
compile the cloud's CA into `ctrl` and so will not trust any other MQTT broker
until it is patched — the panel's **Patchers** tab does that.

Those models are not all the same CPU: W7H is ARM, the rest are Ingenic MIPS.
The patchers that only move files — CA Certificate and Local Camera Streaming —
work on either. MQTT TLS Bypass and Local Storage rewrite machine code, and
Persistent SSH installs a prebuilt binary, so those three are MIPS-only for now
and the tab says so per patch rather than hiding itself.

## The camera in Home Assistant

Apply **Local Camera Streaming** and the bundled go2rtc republishes the
feed as RTSP. The address appears on that patcher's card in the panel and as the
`Camera Stream URL` sensor — copy it from one of those rather than typing it,
because the hostname depends on how this was installed. Paste it into a
**Generic Camera** in Home Assistant.

Two things worth knowing:

- **Do not give Home Assistant the device's own `http://…/main.flv` address.**
  HA opens a stream URL with PyAV, and that one segfaults libav and restarts the
  whole of Home Assistant. The device addresses are listed for VLC and your own
  tooling; go2rtc is there to stand between HA and the device.
- **The device is only streamed from while somebody is watching.** go2rtc dials
  it on the first viewer and drops the connection after the last one leaves, so
  however many people watch, the device sees one connection.
- **It wants a few seconds between connections.** Reopening the stream the
  instant it was closed can fail once; waiting a moment and retrying works. That
  is the device, not go2rtc — it behaves the same when opened directly.

There is no snapshot URL: the device answers every path with the same video
stream, so the MQTT camera entity stays empty and the sensor carries the URL
instead.

## Provisioning over Bluetooth

The **Provision** tab hands a device its Wi-Fi credentials, a custom `apiServers`
URL and a timezone — which is the only way a device ever gets one, so a box
provisioned without it stamps UTC onto its video until it is re-provisioned.

Web Bluetooth only runs on a **secure page**, so this needs Home Assistant served
over HTTPS with a certificate your browser trusts (a reverse proxy, or Home
Assistant's own TLS). With one in place it works from the sidebar as usual,
Ingress included. A localhost proxy on the computer with Bluetooth is another
secure context. The previously linked hosted page is for camera-equipped Linux
models and does not support ESP32 feeders such as the D4S Gemini.

Chrome or Edge only, on desktop or Android. Firefox, Safari and iOS have no Web
Bluetooth at all.

## Bluetooth accessories (fountains and the Pura Air spray)

An EverSweet fountain (W4, W5, CTW2, CTW3) or a Pura Air spray has no network of
its own. A litter box or feeder within Bluetooth range relays for it, and which
device you choose decides what you get:

| Relaying device | Readings | Control (switches, mode, filter reset) |
|---|---|---|
| A Linux model connected to this app's MQTT broker (T5, T6, T7, D4H, D4SH, after the **MQTT TLS Bypass** patcher) | yes | yes |
| The same Linux model before it is patched (still on HTTP) | yes | no |
| An **ESP32 model** (T3, T4, D3, D4, D4S, Feeder, Feeder Mini) | yes | **no** |

An ESP32 model with stock firmware cannot connect to this app's MQTT broker. It only
trusts PetKit's own certificate authority, and this app does not install modified
firmware. So it talks over HTTP only. It still sends the fountain's readings
(battery, filter, water, pump) by itself, but there is no way to send it a command
for the fountain. The fountain's controls are therefore **unavailable** in Home
Assistant and absent from the panel. Its sensors keep working. The panel marks
such a device **readings only** before you pair anything to it.

The full per-model matrix is in the [device compatibility catalogue](https://github.com/eduardoribeiro/localpaw/blob/main/docs/DEVICE_COMPATIBILITY.md#architecture-and-bluetooth-relay-matrix).

### Reading and controlling an accessory directly, through a Bluetooth proxy

An ESP32 running ESPHome with `bluetooth_proxy: active: true` can carry LocalPaw's Bluetooth
traffic, so a fountain needs **no PetKit device at all**, and an ESP32 litter box or feeder that cannot
pass commands on stops mattering. LocalPaw talks to the proxy over your network with ESPHome's own API
(the one Home Assistant uses). You need:

1. An ESPHome device near the accessory with `bluetooth_proxy: active: true` (ESPHome 2022.12 or later),
   **that Home Assistant does not use as a Bluetooth proxy**. A proxy has exactly one client that it
   answers: the one that last asked it to listen for advertisements. Home Assistant is that client on every
   proxy it uses, so a connection LocalPaw opens through such a proxy is answered to Home Assistant and
   times out in LocalPaw, and if LocalPaw listens it takes the proxy from Home Assistant and cuts Home
   Assistant's own Bluetooth connections. So: a dedicated proxy for LocalPaw, with `ble_proxy_listen` turned
   on. It needs a **free connection slot** while LocalPaw talks to the accessory (an ESP32 usually offers 3);
   LocalPaw holds a slot only for the seconds a reading or a write takes and releases it afterwards.
   (A way through Home Assistant's own Bluetooth is planned, ADR-0015.)
2. Its address (and, if its API is encrypted, the key) in this add-on's options: `ble_proxy_host`,
   `ble_proxy_key`, and `ble_proxy_listen` on (only for a proxy Home Assistant does not use). Save and restart.
3. **Add device, PetKit, Add through a Bluetooth proxy.** The wizard listens through the proxy and lists
   the PetKit accessories it hears; you pick yours, give its pairing secret (or reuse the one LocalPaw
   already holds), and it **tests the connection for real before anything is saved**.

**If the scan finds nothing** but Home Assistant sees the accessory: a proxy may let only one client listen
to advertisements, and Home Assistant holds it. Connecting does not need that, so enter the accessory by
hand in the wizard (model and Bluetooth address), or switch an accessory you already added from its
Connection card; LocalPaw then connects to it directly.

**Several proxies.** A proxy offers only a few connection slots, and a house is rarely covered by one.
List more in `ble_extra_proxies` (each with `host`, and `key` if encrypted). The wizard's scan listens
through all of them and shows which proxy heard each accessory; a connection goes through the proxy that
heard it strongest and falls back to the next if it is full, out of range or unreachable.

An accessory already added through a device can be switched over in its own page (Settings, Connection)
and back again. It is reached one way or the other, never both: a fountain accepts one Bluetooth
connection at a time, and once it is direct the PetKit device is told to stop scanning for it.

What to know:

- **Close any other controller first.** A phone running the PetKit app, or another integration, holding
  the fountain will make the connection fail. The panel says so in words.
- **The pairing secret** is the one PetKit's account made when the fountain was first set up. The easiest
  way to have LocalPaw hold it is to add the accessory through a PetKit device first (Import from
  PetKit) and then switch it. LocalPaw never writes a new secret into an accessory.
- **If another integration set the accessory up first** (for example, Home Assistant's PetKit BLE
  integration), the secret it wrote is not PetKit's account secret and is not visible to LocalPaw or to
  any PetKit capture. It is whatever that integration stored for itself; recovering it means finding that
  integration's own saved configuration (its HA config entry, including inside an old backup if it has
  since been removed). Once you have it, it goes in the wizard's secret field unchanged.
- **Hardware-verified on a CTW3** through an ESPHome Bluetooth proxy (2026-12-07): connects, reads state
  and accepts a write, with the accessory's own 8-byte secret entered as 16 hex digits (no padding
  needed). PetKit's own 12-hex-digit account secret still needs zero-padding, tried at the end first and,
  if refused, at the start; the log says which one worked (`accepted secret form`). If your accessory
  refuses both, please report it with the log line.
- Home Assistant entities, history and controls are the same as for a relayed accessory.
- Direct Bluetooth through an adapter on the LocalPaw host (the `bleak` library) is planned, not built.

## Petlibro devices (experimental)

Off by default and **checked on one device so far**, a Dockstream 2 Cordless: connecting, readings, the Home
Assistant entities and the pump and light switches work there. The protocol is taken from the published notes of
another project (see `THIRD_PARTY.md`), so every other Petlibro model is untried. It is here so it can be tried and
so problems can be reported.

A Petlibro device dials `mqtt.us.petlibro.com` on plain MQTT port **1883**, and on Home Assistant OS that port is
the Mosquitto add-on's. So LocalPaw runs its own broker for Petlibro on a separate port (`petlibro_port`,
18830) and the device's traffic is redirected there. LocalPaw never changes your router or DNS itself, and it
never restarts a broker a device is connected to (a restart reboots the devices).

Port **18830** is deliberate: the Mosquitto add-on already publishes host port 1884, and a redirect aimed
there lands on Mosquitto, which accepts the connection and closes it, so nothing reaches LocalPaw.

1. Set `petlibro_enabled: true` (and `petlibro_timezone` if the add-on's own zone is not yours), map the
   Petlibro port under Network, and restart LocalPaw.
2. **Remove the DNS override** that points `mqtt.us.petlibro.com` at Home Assistant. If the device and Home
   Assistant share a network, the device would otherwise talk straight to Home Assistant's port 1883 (Mosquitto)
   and never cross the router.
3. **On your router**, redirect that one device's port-1883 traffic to LocalPaw, and keep its internet blocked
   for everything else:

   ```
   -s <DEVICE-IP>/32 -p tcp --dport 1883 -j DNAT --to-destination <LOCALPAW-HOST-IP>:18830
   ```

   (iptables or nftables syntax; OpenWrt, OPNsense and pfSense can all express it as source-based port
   forwarding; UniFi is described below.) This also works for firmware that never looks the name up.
4. **Add device, Petlibro, Point it at LocalPaw.** Enter the serial number; LocalPaw opens a two-minute window
   for exactly that serial, and the device's own login is learned the first time it connects. It is stored in
   `petlibro.json` in the add-on's data, never logged and never shown. Power-cycle the device so it reconnects.

Another device, or the same one with a different login, is refused: an enrolled login is never overwritten, and
**Forget this device** (in the device's drawer) is the only way to change it. A Petlibro device never sees a
PetKit topic, and the reverse.

What works now: connecting (including the MQTT 3.1 hello the Cordless sends), answering the device's time request and
start event, showing what it reports on the Devices page, and Home Assistant entities (water, battery, low water, filter date, signal, and the pump and light as switches,
which work on the Dockstream 2 Cordless; each switch leaves a receipt under *Commands*). What does not: history, a proxy to Petlibro's cloud, and every model
other than the Dockstream 2 family (checked on a Dockstream 2 Cordless only). Please report what your device does, with the log.

### Joining a broker you already run

If your Petlibro devices already reach a broker you run (Mosquitto, usually, with the DNS override or router rule you set up for another tool), LocalPaw does not need its own. Set `petlibro_enabled: true` and either `petlibro_use_ha_broker: true` (Home Assistant's broker, with the login LocalPaw already has) or `petlibro_broker_host` and its login. Then nothing changes for the devices, there is no port to map or redirect, and LocalPaw never touches the broker's own settings, so it never restarts one a device is connected to.

Two things differ from LocalPaw's own broker:

- **The broker, not LocalPaw, decides who may connect**, so LocalPaw listens only to devices you enrol: in *Add a device*, give it the serial number, and LocalPaw listens to that serial for a short time, then keeps it. A message from any other serial is ignored. The login LocalPaw uses must be allowed to read `dl/#` and publish to the devices' `dl/…/sub` topics.
- **No device login is learned**, so Petlibro proxy mode (which signs in to the cloud as the device) is not available for a device enrolled this way.

The `petlibro_port` option and its mapping are not used in this mode. With TLS on, the broker's certificate is not verified.

### The redirect on a UniFi gateway

On UniFi, **Port Forwarding does not do this**: it only handles traffic coming in from the internet. You need
a **Custom NAT** rule (a Destination NAT, DNAT) for the device's own traffic. The menu moved between versions:

- Network 9.4 and 10.x: **Settings, Policy Table, Create New Policy, NAT**
- Network 9.3: **Settings, Policy Engine, NAT, Create New**
- Network 8.x: **Settings, Routing, NAT**

Create a **Destination NAT** rule like this (field names vary a little by version):

| Field | Value |
|---|---|
| Type | Destination NAT (DNAT) |
| Protocol | TCP |
| Interface / In interface | the network the device is on (the one its traffic arrives from) |
| Source | the device's IP address (give it a fixed address first) |
| Destination address | *any*, or the address `mqtt.us.petlibro.com` resolves to |
| Destination port | `1883` |
| Translated IP address | your Home Assistant host's IP |
| Translated port | `18830` (your `petlibro_port`) |

**If the device and Home Assistant are on the same network**, add a second rule of type **Masquerade** for
traffic from the device to Home Assistant's address on port `18830`. Without it Home Assistant answers the
device directly instead of through the gateway, the device sees a reply from an address it never contacted,
and drops it: the connection looks like it never happened.

Check it before touching the device. From another computer, `nc -vz <HOME-ASSISTANT-IP> 18830` must connect
(that proves the port is mapped under Network). Then power-cycle the device. When its traffic arrives, the log
says `Petlibro broker: a connection from ...` whatever happens next; if that line never appears, the traffic is
not reaching LocalPaw yet, and the problem is the redirect or the DNS override, not the device.

## Troubleshooting

- **No entities appear:** confirm the device reached it (the log
  shows `Signup` / `State report`), and that the MQTT integration is configured.
- **Controls show "unknown":** they render from device settings; they populate
  from defaults immediately and update on the first change.
- **Device shows unavailable:** it hasn't reported within `offline_timeout`.
- **T4 repeatedly signs up without connecting:** some T4 devices require their
  original PetKit MQTT product key. In the device's panel, set **MQTT product
  key** to the `productKey` observed in the PetKit API response. Disconnect
  the device from MQTT first, save the key, and restart the device. The local
  device name and secret stay unchanged. Captures can contain credentials, so
  do not share the raw response. New ESP32 devices automatically retain the
  key if proxy mode sees a successful PetKit credential response. Existing
  identities are left alone; offline provisioning cannot discover that key.
  The key's exact role is not yet established.
- **Device connects but then does nothing:** power-cycle it before investigating
  anything else. The firmware can abort its own start-up sequence part-way and
  carry on looking healthy — the process stays alive and the MQTT session
  authenticates normally, so from this side it is indistinguishable from a
  device that simply has nothing to say. Seen on a T5 and on a W7H; a reboot
  fixed both. If it comes back, the device's own `devRun.log` in **Device logs**
  names the file and line that handled each response, which is how the T5's
  cause was found.
- **Wrong sensor values:** the state parser is tuned from limited samples — turn
  on `capture` and open an issue with the collected `*.jsonl` — but read the
  warning under **Getting help** first.

## Getting help

- The **Log** tab shows every request a device makes, and can save it to a file
  to attach to an issue.
- The **Setup** tab has connection diagnostics and the exact values a device
  needs.
- Turning on **Traffic capture** (Settings, Diagnostics) records raw payloads to
  `/data/capture/*.jsonl`. That is the single most useful thing to attach when
  something is wrong for a device model this project has not verified — see the
  supported-device table in the repository README for which those are.

  **⚠ Read a capture before you post it.** A capture is a verbatim recording of
  everything the device said and was told; nothing in it is filtered, because it
  is only useful if it is exact. Any of these files can contain your **Wi-Fi
  SSID**, LAN addresses, the device serial and its signing secret, and if proxy
  mode was on, `proxy_http.jsonl` and `proxy_mqtt.jsonl` also carry the full
  exchanges with PetKit **including your account credentials**. Attach only what
  the question needs.

### D4S feeding history API

`GET /api/feeding-history?device=123&start=2026-11-01&end=2026-11-30&group=day`
returns daily D4S feeding totals; use `group=month` for monthly totals. Dates
are inclusive and use the server's local timezone. The API reports **portions**,
not measured grams. `coverage: unknown` means the server cannot prove all
feeds were received, and `unknown_amount_episodes` counts reports without both
hopper quantities. Empty periods are not returned. Feeding origin is currently
identified as manual only when a completion echoes the unique ID of a
feed requested from the panel or an HA entity. Other origins remain unknown;
the D4S field named `manual` does not reliably identify manual feeds. Only events retained at upgrade can be backfilled; reports lost
while the server was offline are included only if the device later resends them.

The history is kept in the same persistent SQLite database as device events.
It survives normal restarts and raw-event retention as long as the `/data`
volume is preserved. The panel API has the same access controls as the existing
panel: an exposed standalone panel must be protected by the operator.

### Persistent service diagnostics

The service keeps up to five 2 MiB diagnostic files under
`/data/diagnostics/service.jsonl` (or the configured standalone data directory).
The **Activity, Logs** page's **Persistent service diagnostics** section shows recent entries.
To avoid saving device credentials and other runtime data, the files contain log
levels, source locations, static message templates and exception class names;
interpolated values, exception messages and tracebacks are not stored. They are
therefore less detailed than the current live application log. Raw traffic
capture remains separate and opt-in.

### Preview feeding history locally

From the `addon` directory, run `.venv/bin/python tools/history_preview.py` and
open `http://127.0.0.1:18099/`. Open **Timeline → Feeding history**. The preview
uses synthetic D4S events in a temporary directory, does not connect to a feeder
or MQTT broker, and deletes its temporary data on exit. Press Ctrl-C to stop it.
