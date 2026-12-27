# Moving from Petlibro Local to LocalPaw

For someone running [smcneece/petlibro-local](https://github.com/smcneece/petlibro-local) (LPW-113). The two do the same
job for the same devices, so run **one** of them at a time: a device speaks to one broker, and both announce Home
Assistant entities under the same names.

Everything below is `reported`: it was written from that project's code and data file, not from running both side by
side. Nothing here sends anything to a device.

## What moves, and what does not

| Moves | How |
|---|---|
| Feeding plans | Read from `_feeding_plans` (UTC times and weekdays), converted to local meals in the zone it recorded (`_feeding_plans_tz`, else its `feeder_timezone`, else LocalPaw's own), and stored. **They are not sent**: press Send plan when you are ready. A plan already stored here is kept unless you ask to overwrite it. |
| Upkeep | Filter life, cleaning interval and last cleaned (fountains); desiccant, bowl, housing and food refill intervals and last done (One RFID, Granary). |
| Pets and tags | Matched to LocalPaw's pets by name (ignoring case) and listed with their collar tag. Add `"link_pets": true` to the import and a matched pet gets the tag as a `petlibro` link, keeping the links it has. A pet is never created; one with no match is listed so you can add it. |
| Devices | **Not copied.** A device is enrolled again here (the login is learned then), so nothing in `mqtt_user`/`mqtt_pass` is read into the report. |

Not carried at all: its notification settings (LocalPaw's own are ADR-0019), thresholds such as `low_water_grams` and
`battery_low_pct`, display and sound hours, the feed unit and calibration, paused schedules, image URLs. The report names
the ones a device had set, never their values.

## Home Assistant entities

Both projects use the unique id `petlibro_<serial>_<key>`, so an entity whose key is the same keeps its entity id and
history when LocalPaw announces it (its device changes: Petlibro Local's is `petlibro_local_<serial>`). The report lists
every entity Petlibro Local could have made for a device as one of:

- **kept**: same key and component. Nothing to do.
- **renamed**: LocalPaw has it under another key (for example `intake_today` is `water_today_ml`, `display_switch` is
  `display`). The old entity goes unavailable and a new one appears. To keep automations, rename the new entity to the
  old entity id in Home Assistant (Settings, Devices, the entity, Settings, Entity ID), after deleting the old one.
- **none**: LocalPaw has no equivalent yet (a Polar's plate controls, a feeder's last eating duration, the door button).

## Order of work

1. In Petlibro Local, note the devices and their serials. Copy its data file `/data/petlibro_local.json` (on Home Assistant
   OS it is in that add-on's data folder under `/mnt/data/supervisor/addons/data/`).
2. In LocalPaw, enable Petlibro and map its broker port. Post the file to `POST /api/petlibro/migration` to see the
   report (nothing is written). A panel screen for this is still to come.
   Create your pets in LocalPaw first, with the same names, if you want their tags linked.
3. **Stop** Petlibro Local. Then post `{"file": <the file>, "apply": ["<serial>", ...]}` to import the plans and upkeep (add `"link_pets": true` to link the collar tags too).
4. Point each device at LocalPaw and enrol it (the enrolment window, one serial at a time).
5. In Home Assistant: delete the old Petlibro Local devices and rename any "renamed" entities. Link by hand the tags of any pet that was not matched.
6. Press **Send plan** for each feeder once its clock and the plan look right.
7. Remove Petlibro Local's Mosquitto user and any entity left behind (for example "Light Schedule") once nothing uses them.

## Rollback

Nothing in Petlibro Local is changed by any of this, so going back is: stop LocalPaw's Petlibro (or turn
`petlibro_enabled` off), point the devices back at the Petlibro Local broker, and start it again. Plans that were sent
from LocalPaw are on the feeder until Petlibro Local sends its own; check the feeder's meals in the Petlibro app. Entities
you renamed in Home Assistant keep their new names; rename them back if you want the old unique ids.
