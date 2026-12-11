# Design system: the website's identity in the panel

Ticket LPW-163. Status: **proposed** (2026-12-11). Owner direction: the device pages were redone, but the
panels, drawers, Settings and the rest still look exactly like PetKit Local. A product sold as new cannot ship
that. The whole interface follows the **website** (`website/style.css`): its colours, card styles, tabs, menu and
type. [DESIGN.md](../../DESIGN.md) says why; this says how.

## What differs today

| | Website | Panel (`styles.css`, 2,790 lines) |
|---|---|---|
| Ink / text | `#172c3c` | `#1c1e21` (neutral grey) |
| Accent | `#006e9d` (accessible), `#03a9f4` (highlights), deep `#075c84` | `#0aa2e6` / `#0284c7` |
| Page | `#f8fafc`, sections tinted `#e1f3fc`, `#eaf3f8`, `#dceff9` | `#f4f6f8` grey, white cards |
| Cards | tinted blocks `#edf5f9` / `#e3f3fb`, one **deep** card `#075c84`; radius 7 to 8, no border, soft shadow on raised ones | white, 1px grey border, radius 9 to 12 |
| Tabs | text only, **2px underline** `#006e9d` on the active one, bold | pill buttons on a grey track |
| Buttons | **ink** fill, hover turns blue and lifts 2px; outline `#bed0db`; light `#bceaff`; radius 6 | blue and grey rounded |
| Type | Inter, then the system stack; headings 650, tight tracking (`-.05em`), one italic Georgia word | system-ui only, 700 |
| Labels | 10px, weight 800, letter-spacing 1.5 to 2px, uppercase "eyebrows" and index numbers | none |
| Icons | round 37 to 42px badges on a soft blue disc | line icons inline |

## Principles

1. **One look, everywhere**: standalone and inside Home Assistant. This **changes** DESIGN.md's earlier line
   ("consume Home Assistant theme variables first"): an Ingress iframe does not inherit them anyway (LPW-92), and
   a recognisable product beats a chameleon. Home Assistant's light or dark preference is still followed.
   *Open decision, see below.*
2. **Tokens first, then components**, so a later change is one edit. Every colour, radius, shadow and size in
   `styles.css` becomes a variable named in the TOKENS section; no hex in a rule.
3. **Nothing is lost.** Every control, state and route keeps working; this is paint and layout, not behaviour.
   Entity ids, API and URLs are untouched.
4. **Honest states survive the restyle**: unknown, pending, reported, offline and zero stay visibly different
   (LPW-85), and the Petlibro receipts stay.
5. **Offline-first**: no web font is fetched. Inter is used if installed, then the system stack, as the website
   does (it also loads no font file).
6. **Accessible by token**: the contrast pairs are fixed in the token table below and tested, `#03a9f4` is never
   text on white, focus is a 3px `#03a9f4` outline, reduced motion removes the lift.

## Tokens (light, then dark)

| Token | Light | Dark | Use |
|---|---|---|---|
| `--ink` | `#172c3c` | `#e6eef3` | text |
| `--muted` | `#566e7d` | `#9db3c0` | secondary text |
| `--paper` | `#f8fafc` | `#0e1b25` | page |
| `--tint` | `#edf5f9` | `#14283a` | resting card |
| `--tint2` | `#e3f3fb` | `#173247` | highlighted card, hover |
| `--soft` | `#e1f3fc` | `#123149` | badges, strips, selected |
| `--deep` | `#075c84` | `#0a6a97` | the one strong card per view, primary band |
| `--accent` | `#006e9d` | `#4cc2f5` | links, active tab, text accents |
| `--glow` | `#03a9f4` | `#03a9f4` | focus ring, dots, never text on light |
| `--line` | `#dbe7ed` | `#24394a` | hairlines |
| `--ok` `--warn` `--bad` | `#15803d` `#b45309` `#b91c1c` | lighter equivalents | state, always with an icon or word |
| `--r` | 7px | | card radius (buttons 6px) |
| `--shadow` | `0 15px 50px #15374c0a` | none | raised cards only |

The dark values are a proposal to be checked for contrast (AA for text) before they are fixed.

## Components (what each becomes)

- **Shell and menu.** The sticky header becomes the website's: logo and wordmark ("Local**Paw**" in two weights) on
  the left, plain 13px / 650 links, one dark primary button ("Add device") on the right. The active page is
  underlined, not pilled. On a phone the links collapse to a bottom bar.
- **Page title.** An eyebrow (10px, 800, tracked, a `--glow` dot) over a 650 heading with tight tracking; the
  Georgia italic word only on the Devices and Pets pages.
- **Device card.** `--tint` block, radius 7, a round `--soft` badge with the device image or category icon, an
  eyebrow with the model, the name, a state line, then at most two facts and the quick actions. The **deep** card
  is used at most once per page (an alert that needs doing, or the Add device card).
- **Tabs** (drawer, Settings, Activity): text tabs, 2px underline on the active one, `--accent` for it, keyboard
  arrows, no pills.
- **Drawer.** A wide panel from the right on desktop, full-screen on a phone, header with the badge, name, state and
  close; tabs below; content in stacked `--tint` blocks with one concept each.
- **Settings.** A left menu of text items (the active one a left bar), content in stacked blocks, destructive
  actions in their own block at the bottom.
- **Buttons.** `primary` ink fill, hover `--accent`, lifts 2px (not with reduced motion); `secondary` outline;
  `soft` `#bceaff`; `danger` outline in `--bad`. One primary per context.
- **Tables and lists** (history, log, readings): hairlines only, the eyebrow style for column heads, no zebra.
- **Forms.** Labels above, 6px radius, 1px `--line`, `--glow` focus ring, hints in `--muted`.
- **Empty and error states.** A `--soft` block with an icon, one sentence and one action.
- **Pets** keep their photos; the page uses the website's feature-card rhythm (three columns, `--tint`).

## Stages (each its own release, each reviewed on screen before the next)

1. **Tokens and shell.** The variables, the font stack, the header, the page title, buttons, tabs, the focus ring.
   Every page changes colour and chrome at once; no layout change. Screenshots of every page, light and dark.
2. **Devices page.** Cards, the Add device card, alert and state lines; the Petlibro and PetKit cards the same.
3. **Drawer and its tabs.** Including the Petlibro drawer, receipts, schedules and the Bluetooth forms.
4. **Settings and Setup.** The left menu, Cloud proxy, Storage, Diagnostics, the wizard.
5. **Activity and Pets.** Timeline, Logs, History, profile cards.
6. **Phone and accessibility pass.** Bottom bar, 44px targets, keyboard and screen-reader walk-through, AA contrast
   test, reduced motion, Ingress iframe.
7. **The units and preferences page** (ADR-0017) designed in this system, not retrofitted.

Stage 1 is the first to build once this is agreed, because it changes every page and the rest are then smaller.

## Verification (owed at each stage)

- Screenshots, light and dark, desktop and 390px, of every page the stage touches, taken from the running panel with
  fixture devices; the owner reviews them before merge.
- The JS tests that string-check markup keep passing; new class names are added, behaviour hooks (`data-action`)
  are not renamed.
- Prettier on the CSS and JS (CI checks it). A contrast test over the token pairs.
- **Not verifiable here:** the Ingress iframe on a real Home Assistant and a real phone; the owner checks those.

## Open decisions

1. **Follow the website exactly, or follow Home Assistant's theme colours inside Home Assistant?** Proposed above:
   the website's look everywhere (the owner's direction), only light/dark following the host.
2. **The wordmark and logo** in the header: `docs/brand` has the mark; the website's "Local**Paw**" lock-up
   (23px, 800 and 400, tight) is proposed.
3. **Dark palette**: the values above are not designed, only derived; do you want the website to gain a dark mode
   too, so both come from one table?
4. **Imagery**: the website uses one photograph and illustrations; the panel has device images the owner supplies.
   Pet photos stay the user's own.
