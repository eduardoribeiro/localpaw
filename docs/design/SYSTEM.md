# Design system

Ticket LPW-163, decision [ADR-0018](../adr/0018-panel-design-system.md), direction in [DESIGN.md](../../DESIGN.md).
Source: the OpenDesign concept of 2026-12-11, kept outside the repository; what it fixed is recorded here.

## Principles

1. **Home Assistant variables first, fallbacks second.** Every colour role reads a Home Assistant theme variable
   and falls back to a LocalPaw value, so the panel follows the host when embedded and stands alone otherwise.
2. **Not Home Assistant's look.** 4, 6 and 8 px radii, hairline dividers, one accent, no pills.
3. **Real tabs.** An underline (or a side bar in Settings) marks the active one; never buttons posing as tabs.
4. **Material Design Icons** (`js/icons.js`, from `@mdi/js`, bundled, offline). No emoji, no icon fonts.
5. **One screen per concept for every manufacturer.** Cards, drawer, feeding plan, history and receipts are built
   from capabilities. A brand is a label and an "Experimental" badge, never a layout. A new manufacturer adds
   capabilities, not screens.
6. **Honest states.** Unknown, pending, reported, stale, offline and zero look different, always with a word or an
   icon, never colour alone. A command reads Sent, Acknowledged, Confirmed or Failed, and a failure keeps its reason.
7. **The design does not invent features.** A screen, tab or control the product cannot back yet is not built because
   the concept has one (no Petlibro Settings tab until it has settings). When the feature arrives it is built in the
   place and style already fixed here, not designed again.
8. **Nothing is lost.** Entity keys, API, URLs and `data-action` hooks do not change with the look.

## Tokens

In `styles.css` (section TOKENS), light default, dark independently chosen. The older names (`--bg`, `--card`, `--fg`,
`--mut`, `--line`, `--accent`) are aliases of these while the stages land; new rules use `--lp-`.

| Token | Reads (Home Assistant) | Light | Dark |
|---|---|---|---|
| `--lp-bg` | `--primary-background-color` | `#f8fafc` | `#0d161d` |
| `--lp-bg-2` | `--secondary-background-color` | `#eef3f7` | `#121e27` |
| `--lp-surface` | `--card-background-color` | `#ffffff` | `#172530` |
| `--lp-line` | `--divider-color` | `#dce5eb` | `#2a3c49` |
| `--lp-text` | `--primary-text-color` | `#172c3c` | `#e8f0f5` |
| `--lp-text-2` | `--secondary-text-color` | `#566e7d` | `#a3b6c3` |
| `--lp-accent` | `--primary-color` | `#03a9f4` | `#03a9f4` |
| `--lp-accent-text` | | `#006e9d` | `#5cc8f5` |
| `--lp-btn-bg` / `-fg` | | `#006e9d` / white | `#5cc8f5` / `#04202e` |
| `--lp-ok` `--lp-warn` `--lp-err` | `--success/warning/error-color` (dots only) | text-safe, with a `-bg` tint | lighter, with a `-bg` tint |
| `--lp-info` `--lp-off` `--lp-exp` | `--info/disabled-color` | | |
| `--lp-r-sm` `--lp-r` `--lp-r-lg` | | 4, 6, 8 px | |

`--lp-accent` (the host blue) is for fills, dots and the focus ring. It is **not** text-safe on light grounds, so text
and buttons use `--lp-accent-text` and `--lp-btn-*`. Type is Inter if installed, then the system stack. Headings 650.
Spacing is a 4 / 8 scale. Motion is 150 / 240 / 360 ms, removed under `prefers-reduced-motion`.

## Components

- **Shell.** Header with the logo, four tabs (Devices, Pets, Activity, Settings, each with an icon), Add device,
  theme and connection state. Under 680 px the tabs become a bottom bar of four. Inside Home Assistant a slim header.
- **Tabs.** One tab stop per list; Left/Right (Up/Down in a vertical menu) move and wrap; Home and End jump; linked
  to a tabpanel; `#<device>/<tab>` opens a drawer on a tab; empty tabs are not rendered.
- **Settings** is a left menu (a scrolling tab row on a phone): Connection, Storage, Diagnostics, Cloud proxy,
  Patchers, Bluetooth set-up, Preferences (ADR-0017).
- **Device card.** Image or category icon, name, model, state badge, an alert line first, then at most two facts and
  the quick actions. One card layout per category (feeder, litter box, fountain, purifier, camera); the brand is a label.
- **Device drawer.** From the right on desktop, full screen on a phone; header with icon, name, model, state and
  close; tabs Overview, Settings, Advanced, Timeline; stacked blocks of one concept each; physical actions ask first.
  Focus moves to close, is trapped while open, and returns to the card.
- **Badges** (Online, Needs attention, Offline, Waiting for it to connect, Pending, Failed, Stale, Experimental):
  a dot shape plus a word. **Command receipts** are live regions.
- **Buttons.** One primary per context (filled `--lp-btn-bg`); secondary outline; soft; danger outline; icon buttons
  44 px. **Forms** have labels above, 6 px radius, a 2 px focus ring.
- **Lists and tables:** hairlines, no zebra. **Empty, loading, error:** a tinted block with an icon, one sentence and
  one action. **Dialogs, toasts, help popovers, lightbox** as in the concept's reference sheet.

## Stages

Each is a ticket, a release and a screen-checked PR.

| Stage | Ticket | Release | Scope |
|---|---|---|---|
| 1 | LPW-164 | 3.23.0 | Tokens, icons, header tabs, bottom bar, buttons, no emoji |
| 2 | LPW-165 | 3.24.0 | Devices page and cards |
| 3 | LPW-166 | 3.25.0 | Device drawer, capability-driven for every manufacturer |
| 4-5 | LPW-167 | 3.26.0 | Activity, Pets, Add device wizard tabs and icons (Preferences moved to LPW-155) |
| 6 | LPW-168 | 3.27.0 | Phone and accessibility pass, sign-in, states, Ingress |
| follow-up | LPW-170, LPW-171, LPW-172, LPW-173 | 3.28.0-3.32.0 | Inner blocks of the drawer tabs; reasons for disabled actions; `styles.css` cleanup; drawer offline warning |
| follow-up | LPW-174 | open | Camera and AI drawer blocks checked on a real device (hardware) |

## Verification owed at each stage

Screenshots, light and dark, 1280 and 390 px, of each page touched, from the running panel; keyboard and screen-reader
walk-through; the tests that string-check markup stay green; Prettier; AA contrast on the token pairs.
Not verifiable here: the Ingress iframe inside a real Home Assistant, and a real phone.
