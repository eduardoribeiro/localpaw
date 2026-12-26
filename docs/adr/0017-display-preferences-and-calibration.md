# ADR-0017: Display preferences and portion calibration

Status: **accepted** (2026-12-21). Ticket LPW-158, for the story LPW-155. Applies to every manufacturer.

## Context

LocalPaw stands in for a manufacturer's cloud, and a cloud shows a household its pet's water and food in the
units that household chose: Petlibro's account keeps a feed, a water and a weight unit; PetKit's app has its own.
Without an account those choices have nowhere to live, so the panel shows raw device units: grams for a scale, a
portion for a feeder (a PetKit portion is a raw device unit, about 10 per portion; a Petlibro portion defaults to
1/12 cup and some feeders report their own gram ratio).

What the references do (read 2026-12-11, facts only):

- **Petlibro Local** (MIT) keeps *display* settings of its own and sends none to a device: measurement system
  (auto, metric ml, imperial fl oz), time format (auto, 12, 24), language, a timezone for its feeders. Food is a
  separate, per-device **calibration** the owner measures on a kitchen scale (`calibrated_grams_per_portion`, always
  stored in grams).
- **Petlibro's cloud API**, as documented by `jjjonesjr33/petlibro` (GPL-3.0): account settings for the three unit
  types, and a device `unitType` (1 cup, 2 oz, 3 g, 4 mL). Whether a device's own MQTT report carries one is
  **unknown**; the owner expects it does not. Nothing here depends on it.

## Decision

1. **Display only.** A preference changes how LocalPaw *shows* a value. It is never sent to a device, by any
   manufacturer, unless a device is shown to take it and a separate decision says so. LocalPaw behaves as the cloud
   would for display, because that is what the user expects from a local cloud.
2. **Three preferences, household-wide:** measurement system (metric or imperial: water, weight, temperature),
   time format (12 or 24 hour) and language. Each is `auto` by default. An optional per-device override can come
   later; it is not part of the first slice.
3. **Where `auto` comes from follows ADR-0016's principle.** Inside Home Assistant, from Home Assistant (its unit
   system, time format and language), so the user configures nothing. Outside it, from the browser's locale, and
   the operator may set each explicitly in Settings. An explicit choice always wins.
4. **Entities keep their native unit and never change.** A Home Assistant sensor is published in the unit the
   device reports (g, %, days) with its device class, and Home Assistant converts for display. No entity key, unique
   id or value changes on upgrade (AGENTS.md: entity keys are user state). The preferences therefore affect the
   panel, exports and notifications, not MQTT discovery.
5. **Food is a portion until it is measured.** A feeder's amount is shown as portions. It is shown in grams or
   ounces only where (a) the device states its own ratio (`portionToGramRatio`, `reported`), or (b) the owner has
   calibrated that feeder: a per-device `grams_per_portion`, stored in grams, entered from a kitchen-scale
   measurement, and labelled "calibrated by you". A shown gram value says which of the two it is. No table of
   portions to grams is built in. *Amended 2026-12-26:* PETKIT itself states that one feeder portion is "generally
   about 10 g (roughly 1/12 to 1/10 of a cup), though the exact weight shifts with kibble size and density". The
   Preferences page may offer that as an **estimate**, labelled as PETKIT's own figure beside a feeder that is not
   calibrated, and never as the owner's measurement and never in place of one; panel cards still show portions
   until the owner calibrates (or a device states its own ratio). Petlibro has no such figure here, so its feeders
   say "not calibrated". The measurement is stored in `portion_calibration.json` for PetKit feeders and in each
   Petlibro device's own settings, and is read and written through `GET`/`PUT /api/calibration`.
6. **Estimates say so.** Water is the one thing a scale measures, so a drop in the reservoir is shown as the scale's
   reading. A *consumed* amount is derived (the cloud may correct for evaporation and refills in ways we have not
   seen); it is labelled an estimate and never presented as the manufacturer's figure. A feeder's eaten amount is
   inferred at best.
7. **Storage.** One small JSON file in the data directory (`preferences.json`), atomic like `devices.json`, plus the
   calibration inside each device's own record. Panel API: `GET`/`PUT /api/preferences`, behind the same panel
   authentication as every other write. A value outside the allowed set is refused, not coerced.
8. **Conversion lives in one module**, with the factors written once (g, oz, kg, lb; ml, fl oz; C, F) and tests for
   round trips and rounding; panels and exports call it and never convert by hand. Time is formatted with
   `utils/timeutil` and the zone rules already there.

## Consequences

- Nothing about a device changes, so no hardware check is needed for the preferences themselves. The calibration
  wizard measures the owner's feeder, so its numbers are the owner's, not a claim about the model.
- PetKit and Petlibro share one settings space and one converter instead of each growing its own.
- Deferred, each its own ticket: the per-device override; notifications (Petlibro Local formats times in them; ours
  are undecided, LPW-112); Home Assistant statistics for derived consumption.

## Open questions

*Checked 2026-12-21 against Petlibro Local's source (facts only):* its protocol documents show a device reporting
grams (`currentWeight`, `weight`) and portions (`grainNum`) with no unit field, so the units are the app's display
setting and the first question below is answered: nothing to read from the device. Its only read of Home Assistant
is `/config`, used for the HA version, and its frontend takes the language list from the browser's
`navigator.languages`; I found no code that reads Home Assistant's unit system or time format, so that stays to
be checked on a real instance.

- Does a Petlibro device's own report carry a unit? Check the captured reports; the answer would only add a
  `reported` note, not change the decision.
- Where the Home Assistant values come from in an app (the Supervisor's `/core/info` and `/core/api/config`) needs
  one check on a real instance, as ADR-0016's mechanics do.
- The calibration wizard's flow (how many measurements, outlier handling) is a design for the build ticket.
