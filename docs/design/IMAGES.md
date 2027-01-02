# Device photos and brand logos

The panel shows a product photo on each device card and a logo on each brand tile in the Add device
wizard. Both are plain PNG files, supplied by the owner:

| Folder | File name | Used by |
|---|---|---|
| `addon/localpaw/web/static/devices/` | `<codename>.png`, e.g. `t4.png`, `ctw3.png` | the device card (an accessory uses its model's codename) |
| `addon/localpaw/web/static/brands/` | `<brand>.png`, e.g. `petkit.png` | the brand tile in the wizard |

A model with no photo falls back to a line icon for its category; a brand with no logo shows its name.
`tests/test_device_images.py` checks that every photo is named after a codename the panel knows and that
every brand the wizard lists has a logo.

## What is there

| File | Product | Notes |
|---|---|---|
| `devices/t4.png` | Pura Max | the white box with the orange window |
| `devices/t5.png` | Pura Max 2 / Purobot Max Pro 2 | the box with the camera arm (mapping confirmed by the owner) |
| `devices/t6.png` | Purobot Ultra | the round drum with the camera (mapping confirmed by the owner) |
| `devices/d4.png` | Fresh Element Solo | the phone mock-up in the source was cropped out |
| `devices/d4s.png` | Fresh Element Gemini | the phone mock-up in the source was cropped out (a few pixels of the bowl's edge with it) |
| `devices/d3.png` | Feeder D3 | the silver-topped feeder (identified by the owner); a small source, 225 px |
| `devices/ctw3.png` | EverSweet Max 2 | |
| `devices/d4sh.png` | YumShare Dual-Hopper | |
| `devices/plwf116.png` | Petlibro Dockstream 2 Cordless | a Petlibro card asks for the lowercased model code |
| `brands/petkit.png`, `petlibro.png`, `tuya.png` | brand logos | |

Still without a photo: T3, T7, the other feeders (D4H, Feeder / Feeder Mini), the other
fountains (W4, W5, CTW2, W7H) and the K2 / K3 purifiers.

## Rights

The photos and logos belong to their manufacturers. They are included by the repository owner to
identify which products LocalPaw talks to, and the wizard says so beside the brand tiles: LocalPaw is
independent and not endorsed by them. Anyone adding a file takes the same responsibility, and a
manufacturer that asks for its image to be removed gets it removed.

## Preparing a new photo

Square or portrait, about 480 px on the longer side, PNG, under 200 KB, product only (crop out phone
mock-ups and captions). Off-white photo backgrounds are lifted to white by the stylesheet; a transparent
background is fine too.
