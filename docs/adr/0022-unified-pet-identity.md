# ADR-0022: One pet, many identifiers (unified pet identity)

Status: **proposed** (2026-12-24). Ticket LPW-212, milestone "ADR-0022 Unified pet identity". Decision only: nothing is
built, and the build tickets are filed when this is accepted. It extends what already exists (`pets`, `links_json`,
`device_pet_ids_json`, `resolve_pet_ref`) and changes none of it on day one.

## Context

A home with several brands holds the same animal under unrelated identities:

| Standard | What it is | Seen in |
|---|---|---|
| 134.2 kHz, ISO 11784/11785 FDX-B | the veterinary microchip under the skin: 15 digits, a country or manufacturer code and a national number | Sure Petcare doors and feeders |
| 13.56 MHz (HF, ISO 14443 or NFC) | a collar tag or card, read by the device; the value is the tag's UID or what the vendor makes of it | Petlibro (One RFID feeder, Dockstream RFID) |
| no tag | a vendor's own pet id (PetKit's `pet_ref`, a camera's face match), or only the animal's weight | PetKit, Whisker, Tuya |

LocalPaw cannot change an antenna: a pet with a chip and a Petlibro tag, or a DIY collar holding both, produces events
under ids that share nothing. What exists today, read from the code on 2026-12-24:

- **`pets`** (`events/models.py::Pet`) has an integer primary key that is also handed to PetKit devices as the face id
  (`discern_pic_payload`) and appears in Home Assistant as the device `petkit_pet_{id}`. Its `links_json` is a list of
  `{manufacturer, ref, label}` ("the identities this pet has in OTHER manufacturers' systems"); `petkit` is reserved there
  because PetKit's own ids live in `device_pet_ids_json`, the aliases `resolve_pet_ref` maps to a pet.
- **Attribution keeps what the device claimed apart from what we proved**: `events.pet_ref` is the raw id, `events.pet_id`
  is set only when `resolve_pet_ref` finds a pet, and `unbound_pet_refs` + `bind_pet_ref` are the discovery flow PetKit
  already has (list unmatched ids, the owner binds one, past events are attributed in one update).
- **Petlibro** (LPW-111) reads a collar tag from a fountain's weight events and names the pet through a `petlibro` link,
  held in the Petlibro module's own `DrinkLog`, because MQTT semantics that are not confirmed must not become counts in
  the shared history (AGENTS.md).
- **Per-pet entities** exist for PetKit only: `localpaw/pet/{id}/state`, five sensors (`ha/entities/pet.py`), recomputed from
  the event store.

The pieces are right; they are three separate mechanisms with three vocabularies, one per manufacturer.

## Decision

### 1. The pet owns identifiers; an identifier belongs to one pet

The pet profile stays the brand-agnostic `Pet` row. It **keeps its integer `id`** as the primary key: that number is in
Home Assistant (`petkit_pet_{id}`), in what devices hold and in event history, and ADR-0009 says identifiers do not
change. A stable `uid` (UUID, nullable, additive per ADR-0005) is added for export, backup and anything outside this
install that needs a reference that survives a restore; nothing inside LocalPaw joins on it.

A new table `pet_identifiers` holds the 1:N collection:

| column | meaning |
|---|---|
| `pet_id` | the owner (foreign key to `pets.id`) |
| `identifier_type` | `iso11784_fdx_b`, `hf_uid`, `vendor_pet_id` (and later `face_id`); a closed list, graded like `events/codes.py` |
| `raw_value` | exactly what the device sent, kept for diagnosis and never rewritten |
| `normalized_value` | the comparison form (below) |
| `brand_scope` | `*` for a type that is universal (a microchip), else the manufacturer whose reader or cloud produced it (`petlibro`, `petkit`) |
| `label` | free text ("collar", "implant") |
| `source` | `owner` (typed or bound in the panel), `import` (from `links_json`/aliases), `learned` (bound from a sighting) |
| `created_at` | |

**Uniqueness is `(identifier_type, normalized_value, brand_scope)` across the whole table**: one identifier names one
pet. Many identifiers on one pet is the normal case, including a dual-chip collar tag.

Normalisation, by type:

- `iso11784_fdx_b`: the 15 decimal digits (a 3-digit country or manufacturer code and a 12-digit national number),
  spaces and dashes removed, left-padded with zeros. A reader may print the 64-bit value in hex or with its bytes
  reversed; **that is unconfirmed per reader** and is a research question for LPW-211 (Sure Petcare), so the adapter
  states which form it saw and the resolver tries only forms the adapter declares.
- `hf_uid`: the UID as upper-case hexadecimal with no separators (4, 7 or 10 bytes). Byte order differs between
  readers, so the scope is the manufacturer: a UID is *not* assumed to mean the same thing across brands.
- `vendor_pet_id`: the vendor's own id as a string, scoped to the vendor. PetKit's integers move here from
  `device_pet_ids_json`; they stay readable there during the transition (rollout step 1).

### 2. Adapters report sightings and know nothing about pets

A manufacturer adapter emits a **sighting**, a small record, and never looks at a pet profile:

```
Sighting(manufacturer, device (identity), identifier_type, raw_value, observed_at,
         source = "read" | "vision" | "weight", activity = "drink" | "eat" | "visit" | "presence" | "door",
         grade = confirmed | inferred | unverified, detail = {...})
```

It hands the sighting to the **Identity Resolver**, a service that owns the table, and receives a **resolution**:
`resolved(pet_id)`, `unknown(identifier)` or `ambiguous(candidates)`. The adapter stores its own rows exactly as it does
now (the raw value as `pet_ref`, the proof as `pet_id`) and may attach the resolution to what it publishes. This is
the PetKit pattern (`pet_ref` versus `pet_id`) lifted out of PetKit. `grade` carries the repository's rule: an
unverified sighting is recorded and shown ("last seen") and **never becomes a count**.

The resolver is a pure lookup over an in-memory index rebuilt from the table at start and on every change. It has no
network, no Home Assistant and no vendor knowledge, so it works with `--no-ha` and offline.

### 3. Unknown identifiers are remembered, then bound by the owner

A sighting whose identifier resolves to nothing is kept in a bounded **unknown cache** (a table `unknown_identifiers`:
type, raw and normalised value, scope, first and last seen, count, the last device and activity; capped at 200 and
pruned after 90 days, both configurable). It is persisted, so a restart does not forget a tag the owner has not yet
looked at. It is the generalisation of `unbound_pet_refs` and replaces it behind the same endpoint.

The owner reaches it three ways, all offered and none automatic:

- **API and panel**: `GET /api/identities/unknown` and `POST /api/pets/{id}/identifiers` (bind to an existing pet) or
  the same with `"create": {name}` (a new pet). Binding an identifier nobody owned backfills the past rows
  that carry it and have no pet (`bind_pet_ref`'s single update, restricted to rows with no `pet_id`). Note this is
  narrower than `bind_pet_ref` today, which rewrites **every** row carrying the ref; see Consequences.
- **Scan mode**: the owner opens a short window for one device ("scan now", like enrolment); the next identifier that
  device reports is offered for binding at once. This is how a vet chip is bound on the day it is first read.
- **Notifications and Home Assistant**: an `unknown_identifier` condition (severity `info`) through the ADR-0019 layer, a
  diagnostic sensor "Unknown tags" counting the cache, and the retained topic `localpaw/identity/unknown`
  (the list, identifiers masked to the last 4 characters).

**No guessing.** An unknown identifier is never bound because "there is only one pet". The existing rule, that a guess
looks right until a second animal arrives, stands.

### 4. Unified MQTT and Home Assistant surface

Existing topics and identifiers do not move: `localpaw/pet/{id}/state`, `petkit_pet_{id}` (a name that predates other
brands, and renaming it would orphan live entities), `localpaw/{petkit_id}/...` and `localpaw/petlibro/{serial}/...`.
New, all additive:

- **Resolved activity event, non-retained**: `localpaw/identity/seen`, one JSON per sighting:
  `{"pet_id": 7|null, "identifier_type", "brand", "device", "activity", "ts", "grade"}`. It is what an automation
  triggers on ("Misty ate at 07:41"), and an unresolved one carries `pet_id: null` and a masked identifier.
- **Per-pet entities, brand-neutral**, added to the pet's existing virtual device and derived from sightings and the
  stores, never from a brand's own entity: *Last seen* (timestamp), *Last seen at* (device name), *Last activity*,
  *Last drink*, *Last meal*, and, **only where an adapter's counts are confirmed**, *Water today*, *Meals today*, *Visits
  today* (the last already exists for PetKit). *Presence* is not offered: no brand reports a pet leaving, so "home" would
  be a guess.
- **Per-device entities** keep their names and gain the pet where they already show one (`Last drink by`, LPW-111).
- Entity keys are user state: new keys are added, none renamed.

### 5. Edge cases

- **One identifier, two pets.** Refused by the uniqueness rule; the error names the pet that owns it, and the owner
  moves it deliberately. A move applies **from then on**: rows already attributed keep the pet they were attributed to,
  because that was the truth when the animal was read. A borrowed collar is therefore a move and a move back.
- **One pet, several identifiers**, including a dual-chip collar: the normal case; any of them resolves to the pet.
- **Weight only** (a litter box that knows a weight and nothing else). A weight is evidence, never an identifier: it
  produces a sighting with `source = "weight"`. It resolves only when the owner has turned weight matching on for
  that device, **exactly one** pet's recorded weight is within the tolerance, and no pet with a read identifier on that
  device is still plausible. Anything else is `ambiguous`: the event stays unattributed and keeps its candidates in the
  detail, `events.pet_id` is not written. Two cats of similar weight therefore never attribute a visit to a guess.
- **Reader or tag disagreement** (two identifiers for different pets in one visit): `ambiguous`, not first-wins.
- **Privacy**: a microchip number identifies an animal and its owner at the vet. It is shown in full only in the pet's
  profile, masked in topics, notifications and diagnostics, and never logged.
- **Persistence**: the tables live in the existing SQLite store; the index is rebuilt at start; nothing needs the cloud
  or Home Assistant.

## Consequences

- One vocabulary replaces three. A new manufacturer (Sure Petcare, Tuya) writes an adapter that emits sightings and gets
  attribution, discovery and per-pet entities without its own mapping code.
- **Backward compatibility.** `links_json` and `device_pet_ids_json` keep working: the resolver reads them as a
  fallback until the import step has copied them into `pet_identifiers`, and both stay readable for at least one release
  after. `resolve_pet_ref`, `unbound_pet_refs` and `bind_pet_ref` keep their signatures and become thin callers of the
  resolver. PetKit's face id contract (the pet's integer `id` handed to the device) is untouched. Petlibro's tag links
  become `hf_uid` identifiers scoped `petlibro`, and `last_drink_by` keeps its meaning.
- **Schema impact**, all additive (ADR-0005): `pets.uid`; tables `pet_identifiers` and `unknown_identifiers`; no column
  is dropped or retyped. The `links_json` reserved-manufacturer rule is dropped when its data has moved.
- A cost: every adapter must emit a sighting, and a wrong `identifier_type` (a tag read as a microchip) misattributes. The
  type list is closed and graded for that reason, and the first adapter to use one must cite a capture.
- **One behaviour change.** `bind_pet_ref` rewrites every row carrying a ref, which suits PetKit's foreign aliases and
  unbinding. The resolver's rebinding is forward-only (section 5), so for a *move* between pets the new rule applies; the
  existing PetKit alias binding keeps its current behaviour until step 5 and is covered by tests before it changes.
  `pets_claiming_ref` (the conflict check for an alias claimed by two pets) generalises to the uniqueness rule.
- A bigger surface to secure: the unknown cache holds identifiers and sits behind the same panel authentication as
  every other write.

## Rollout

1. **Core.** `uid`, `pet_identifiers`, the resolver, the normalisers, and the import of `links_json` and
   `device_pet_ids_json`; `resolve_pet_ref` and `bind_pet_ref` call it. No behaviour changes.
2. **Discovery.** The unknown cache, `GET /api/identities/unknown`, binding in the API and the panel, scan mode,
   the `unknown_identifier` condition and the masked topic.
3. **Petlibro** emits sightings (the tag from drinks, and One RFID eating) instead of its private link lookup.
4. **Per-pet entities** and `localpaw/identity/seen`.
5. **PetKit** emits its `pet_ref` as a `vendor_pet_id` sighting.
6. **Sure Petcare and Tuya** adapters, starting with ADR-0021's research on which FDX-B form PetHubLocal's hub reports.

## Rejected

- **Replace the integer id with a UUID.** It would orphan the Home Assistant devices and entities named after it and
  break the id PetKit devices hold. A `uid` beside it gives portability at no such cost.
- **One identifier string per pet, a "primary tag".** A pet with a chip and a collar has two; picking one loses the other.
- **Per-brand mapping tables** (the current direction). Each new brand would grow its own flow and its own bugs.
- **Auto-binding the only unknown tag to the only pet.** Looks right until the second animal; already refused in PetKit.
- **Treating a weight as an identifier.** Two similar animals make it wrong silently, and it would write `pet_id`.
- **A presence entity.** No brand reports leaving; it would be invented.
