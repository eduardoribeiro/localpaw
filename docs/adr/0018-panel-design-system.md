# ADR-0018: Panel design system

Status: **accepted** (2026-12-11). Ticket LPW-163, milestone "ADR-0018 Panel design system".

## Context

The panel still looks like the PetKit Local project it grew from: pill buttons acting as menus, emoji as
icons, and drawers and Settings in the old style. A product that stands in for several manufacturers' clouds
cannot ship that. The owner commissioned a concept (OpenDesign, 2026-12-11) and chose it as the interface,
subject to small adjustments made while building.

## Decision

1. **Colour roles come from Home Assistant's CSS variables, with fallbacks.** `--primary-color`,
   `--primary-text-color`, `--card-background-color`, `--divider-color` and the rest are read first, so the panel
   follows the host inside Home Assistant and still looks right standalone. Text-safe accent values are fixed
   tokens, because the host's blue fails contrast as small text. Light is the default, dark is an independently
   chosen set.
2. **Not Home Assistant's look.** No pill buttons, no heavily rounded cards: 4, 6 and 8 px radii, hairline
   dividers, one accent.
3. **Real tabs and menus**, never buttons posing as them: an underline marks the active tab, with arrow-key
   navigation; Settings uses a left menu (a scrolling tab row on a phone); a bottom bar on phones.
4. **Icons are Material Design Icons** (the set Home Assistant uses), bundled with the panel so it stays offline,
   never emoji.
5. **One screen per concept, across manufacturers.** A device's card, drawer, feeding plan, history and
   command receipts are rendered from what the device can do (its capabilities), not from who made it. The brand
   is a label and an experimental badge, never a separate layout. A new manufacturer adds capabilities, not
   screens.
6. **Honest states stay visible**: unknown, pending, reported, offline and zero look different, and a command
   shows Sent, Acknowledged, Confirmed or Failed as words.
7. **The concept is direction, not code.** Its tokens, copy, layout and behaviour are the contract; its
   prototype JavaScript, mock data and stand-in icons are not shipped. The panel keeps its own modules, API
   contracts, `data-action` hooks and entity ids.

## Consequences

- `DESIGN.md` and `docs/design/SYSTEM.md` carry the contract; the concept folder stays out of the repository.
- The work is staged (SYSTEM.md), each stage released and reviewed on screen before the next.
- Superseded: PR #119's website-identity proposal.
