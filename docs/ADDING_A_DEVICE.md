# Adding or improving a device

A guide for contributors, with or without hardware. The aim is that a report from one owner becomes
a tested, honestly graded change. The rule behind all of it: **the capture wins on shape, the
firmware wins on meaning, and nothing is claimed beyond its evidence.** Read
[AGENTS.md](../AGENTS.md) for the invariants and [DEVICE_COMPATIBILITY.md](DEVICE_COMPATIBILITY.md)
for the catalogue this guide ends in.

## 1. Collect a capture

1. In the panel open Setup, Settings and turn **Traffic capture** on. It writes verbatim `*.jsonl`
   files under the data directory. Use the device normally: sign-up, a few heartbeats, and the
   action you want understood (a feed, a clean, a visit).
2. Turn capture off again.
3. **Read the files before you share them.** A capture is exact and unfiltered, so it can hold
   your Wi-Fi name, addresses, device serials and signing secrets (see
   [CONTRIBUTING.md](../CONTRIBUTING.md)). Replace secrets with obvious placeholders, keep the
   structure and the value types, and say what you removed. Never post pairing secrets or tokens.
4. Open the matching issue template (device report, unsupported model, wrong value) and attach the
   redacted lines that matter, not whole files.

Proxy mode (forwarding to the real cloud while recording) is a panel-only diagnostic and is never
needed to add a device; do not ask owners to use it unless nothing else shows the answer.

## 2. Say what kind of evidence you have

Every claim carries one of these (the same words the code uses, in `events/codes.py`):

| Grade | Meaning |
|---|---|
| `confirmed` | Firmware analysis and a real capture agree, or one is decisive alone. |
| `inferred` | Derived from the shape of real content; no firmware name for it. |
| `unverified` | Named by firmware analysis but never seen on the wire. |
| `conflicted` | The two sources disagree; the entry's note says how. Never pick silently. |

And a hardware status for the model as a whole (the README's tiers): `confirmed` (someone ran it),
`protocol-verified` (same firmware family, protocol checked, nobody ran it) or
`supported-untested`. No capture means no claim above `supported-untested`.

## 3. Turn it into a change

Smallest change that matches the evidence:

- **A new codename or spelling:** `utils/const.py` (device type sets) and, if the state keys
  differ, `devices/state_parsers.py`. Usually that is the whole change.
- **Events:** add the code to `events/codes.py`, per device category (codes are not global), with
  a grade and, if known, the firmware function. Never add a private set elsewhere.
- **Entities:** `ha/categories.py`. Entity keys are user state: add, never rename.
- **Commands:** builders under `manufacturers/petkit/`; every command goes through the one delivery
  path. A command that moves hardware needs evidence of the exact payload.
- **Bluetooth accessories:** `devices/ble/`. Pairing secrets are never logged or returned.

Do not copy code, certificates, keys or firmware from projects without a licence, and never add
firmware or OTA serving. Credit sources that informed the change (README, and the reference list
in [REFERENCE_PROJECTS.md](REFERENCE_PROJECTS.md)).

## 4. Add a fixture and a test

- Put the redacted payloads in a test module as literals, as
  `tests/test_events_ingest_real_t5.py` does, with a docstring saying which device, firmware and
  date they came from and what was removed.
- Assert the **shape** (what we parse) and the **meaning** (what we show), and add a case for a
  payload missing a key: device input never raises.
- Run the checks CI runs:

```sh
cd addon && pytest
ruff check localpaw/ tests/
```

## 5. Update the catalogue

Add or edit the model's row in [DEVICE_COMPATIBILITY.md](DEVICE_COMPATIBILITY.md): product,
codename, link, hardware status, firmware seen (and whose it was), locality (`unclassified` unless
you recorded how it was provisioned and a power-cycle reconnect with the internet blocked), and
known issues. `tests/test_device_compatibility.py` fails if the catalogue and the code disagree.

## 6. Open the pull request

Describe the device, firmware and what was and was not tested. Releasable changes carry a
changelog fragment in the same PR (the release picks the version) (see [CONTRIBUTING.md](../CONTRIBUTING.md) and
[addon/CHANGELOG.md](../addon/CHANGELOG.md)). Say plainly what is unverified; a change marked
`supported-untested` is welcome.
