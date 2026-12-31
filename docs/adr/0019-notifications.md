# ADR-0019: A notification layer shared by every manufacturer

Status: **proposed** (2026-12-23). Slice 1 shipped (3.55.0); slices 2 and 3 shipped (channels, settings API, panel); slice 4, the PetKit source, in LPW-237 (it also adds `waste_full` to the default-on kinds with `door_jammed`, which §3 already listed). Ticket LPW-112 (the decision), owner's choice. Amends one line of
`LOCALPAW_MASTER_SPEC.md` (see Consequences).

## Context

A cloud tells a household when something needs it: the feeder is low, the filter is due, the box is full, the device
went quiet. LocalPaw replaces the cloud, so without something here those moments pass unseen unless the owner built
a Home Assistant automation for each entity.

What the references do (read 2026-12-23, facts only): **Petlibro Local** (MIT) ships its own alert system, an in-app
bell, Home Assistant persistent notifications, notify services (mobile, email), ntfy and a webhook, with per-device
rules (offline, back online, low food, low water, filter due, cleaning overdue, desiccant, bowl or housing due, door
jammed, scheduled feed missed, optionally food dispensed). Its "due" alerts repeat at most once a day, and the ones
active when it last ran are remembered so a restart does not announce them again. **PetKit's** own app has its own
notifications; the PetKit side here has the conditions (litter full, low food, errors) as entities but nothing that
delivers them.

LocalPaw already publishes each condition as a Home Assistant entity (`low_food`, `filter_due_soon`,
`desiccant_due`, an availability topic). An automation can use them today, which is the cheapest answer and stays
available. The owner asked for more: a layer in LocalPaw itself, for every manufacturer, that works with or without
Home Assistant.

## Decision

1. **One layer, brand-neutral.** A manufacturer module reports *conditions*; the layer decides when to say
   something and where. A condition is a small record: device (manufacturer, native id, name), a stable `kind`
   (`low_food`, `filter_due`, `offline`, ...), a severity (`info`, `warning`, `problem`), whether it is active now,
   and a short human title and message. A manufacturer's adapter turns its own readings into conditions and nothing
   in the layer names a model or a brand (ADR-0006 boundary: `core/` and the delivery code import no manufacturer).
2. **Edges, not levels.** Something is said when a condition **becomes** active, and optionally when it clears. A
   condition that stays active is not repeated, except a "due" kind which repeats at most once every 24 hours.
   Conditions active when LocalPaw last ran are remembered on disk (one small atomic JSON file), and for a short
   grace after a start nothing is announced as cleared, because a device that has not reported yet is not a device
   that recovered. "Offline" is judged by the same liveness rule as everything else (`devices/liveness.py`), so a
   device that went to MQTT is never called offline for having stopped polling HTTP.
3. **Rules are per device and per kind, default on for the few that matter.** Defaults: low food, low water,
   filter or desiccant due, cleaning overdue, door jammed, offline. Everything else (back online, dispenses,
   informational) is off until chosen. A rule can be switched off for one device or for a kind everywhere.
4. **Delivery is a list of channels the owner configures; there is none by default.** First slice: a **webhook**
   (a JSON POST), **ntfy** (a topic URL, optional token) and **Home Assistant** (a persistent notification, or a
   `notify.<service>` the owner names, through the Supervisor's Home Assistant proxy). A channel that fails is logged
   with its error class, retried a small bounded number of times with a short delay, and never blocks or slows the
   device path; no queue grows without bound.
5. **Privacy.** Nothing is sent anywhere the owner has not typed a destination for. A message holds the device's
   name, the condition and the time. It never holds a credential, a signing secret, an address of the add-on, an
   event payload or an image. A destination's URL and token are secrets: shown masked, never logged, never in an
   exported diagnostic. Egress to a webhook or ntfy is the owner's explicit act, and the panel says so beside the
   field. Nothing in this layer ever reaches a manufacturer's cloud (AGENTS.md: we ask PetKit only when a button
   is pressed).
6. **Settings.** `notifications.json` in the data directory (channels, rules, the remembered active set), written
   atomically. Panel API under the existing authentication, `GET`/`PUT /api/notifications`, and a **Send test**
   action per channel. Writes are validated and refused, not coerced; a destination must be an `http(s)` URL.
   Messages are formatted with the display preferences of ADR-0017 (units, 12/24-hour time).
7. **Out of scope, on purpose:** an in-app inbox or bell (the panel keeps its Logs and the entities keep their
   states), email, SMS or any account-bound service, per-person routing, quiet hours and escalation. Each can be a
   channel or a rule later; none is needed to be useful.
8. **Home Assistant entities stay.** The layer reads the same conditions the entities show; it replaces none of
   them, and an owner who prefers automations loses nothing.

## Consequences

- `config.yaml` needs `homeassistant_api: true` for the Home Assistant channel (the add-on already has
  `hassio_api`). The Supervisor caches `config.yaml` by mtime, so the deploy note in AGENTS.md applies. Outside Home
  Assistant (Container, bare process) the webhook and ntfy channels work and the Home Assistant channel is
  unavailable, and the panel says so.
- **Amends** `LOCALPAW_MASTER_SPEC.md`'s "no competing household dashboard or notification engine": the layer is
  deliberately small (conditions, edges, throttling, four channels), has no UI of its own beyond settings, and is the
  owner's choice of 2026-12-23. It stays that small unless a later ADR widens it.
- PetKit gains notifications it never had, from conditions it already computes.
- Condition kinds are protocol-adjacent names owned by each adapter, so a new one is added with its adapter and
  graded like any other reading; the layer needs no change.

## Slices

1. The core (condition, edge detection, throttle, persisted active set, rules, channel interface) and the Petlibro
   source, with a webhook channel to prove it end to end.
2. ntfy and Home Assistant channels, the Settings API and Send test.
3. The panel's Notifications settings.
4. The PetKit source.
