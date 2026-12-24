- **Petlibro One RFID: display hours and your own icons and animations (LPW-107).** Three new Home Assistant entities
  set when the display is on (Display hours: All day or Custom hours, with an on and an off time), sent the way the
  vendor app does it (display off, then on a second later, times kept). Icons you draw (5 rows of 12 columns, up to 12)
  and animations you build (1 to 140 frames, speed 1 to 10, up to 20) are saved by `POST /api/petlibro/display` and
  appear in the Display icon and Display animation selects within half a minute. Ported from Petlibro Local, credited
  in `THIRD_PARTY.md`. The panel's drawing editors are still to come (LPW-210). Fixture-tested only, so graded `reported`.
