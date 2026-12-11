# UI design

The current contract is [SYSTEM.md](SYSTEM.md) and [ADR-0018](../adr/0018-panel-design-system.md). The prototype below is the earlier
2026-12-06 one and is kept as history; it is superseded.

# Earlier UI prototype

`prototype.html` is a static, offline, clickable prototype of the planned LocalPaw interface. It is
**not** the application: the data is invented and nothing is wired up. Open it in a browser; the
Theme button switches light and dark (the real panel will follow Home Assistant's theme variables
first, see [DESIGN.md](../../DESIGN.md)).

Structure under review:
- **Devices**: one card per device (image, connection badge, key facts, quick actions, settings
  gear) plus an "Add a device" card.
- **Add a device**: Bluetooth set-up, add through a relay, through a Bluetooth proxy, or Wi-Fi.
- **Device drawer**: Overview, Settings, Advanced (everything that can break a device), Timeline.
- **Activity**: Timeline and Logs as one view with a switch.
- **Settings**: everything about LocalPaw itself (what Setup, Capture and Patchers hold today).

Decisions from the owner's review (2026-12-06):
- **Cards lead with what is urgent, then a quick action**: an alert line (hopper low, waste bin full,
  reading stale) and the actions that answer it (Scoop; Feed 1 / Feed 2 on a two-hopper feeder). The
  facts below are secondary; density is fine for now and can be tuned later.
- **Pets is a main page**, not an "AI" tab: profiles created and stored locally, with weight and
  visit history (weight where the model reports it). Pet creation and weight tracking are a later
  improvement; recognition (face/body matching) shows only when a camera device exists. The old AI
  / Pets tab did nothing for the owner's ESP32 devices, which have no camera.
- **Device images:** the owner supplies one image per product (what is there, and what is still missing, is in [IMAGES.md](IMAGES.md)). The panel looks for
  `web/static/devices/<codename>.png` and falls back to the line icon of the device's
  category when a file is missing, so a model without an image still renders. Rights for the supplied
  images are the owner's responsibility; the repository only holds the files the owner adds. A
  user-uploaded photo per device is a later option.

Still open: where capture and patchers live (proposed: Settings > Diagnostics, and the device's Advanced tab)
and the style of the original device illustrations.
