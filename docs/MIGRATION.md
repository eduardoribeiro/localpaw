# Rename and migration plan

Status: **name chosen, Stage B (user-facing text) done** (2026-12-04). The public name is **LocalPaw**,
formerly PetKit Home. The brief's rule stands for the external steps: the name is a working identity
until trademark, domain, package namespace and repository availability are reviewed, and no repository
rename, organisation, domain or package is created without explicit approval (Stage C).

Decisions so far (owner, 2026-12-04):
- The public name is **not** OpenPaw (see "Name clearance"); the owner chose **LocalPaw**.
- User-facing text was renamed in one change; **identifiers stay frozen**.
- The internal documents that used "OpenPaw" as a working codename now say LocalPaw; the files
  `docs/OPENPAW_MASTER_SPEC.md` and `docs/OpenPaw_Interactive.html` were renamed to `LOCALPAW_...` and
  `LocalPaw_...`. `.agents/prompts/architecture.md`, the owner's original brief, is left as written.

## Name clearance

OpenPaw was checked on 2026-12-04 using public registries and APIs. This is **not legal advice and not
a trademark search**; availability changes.

| Check | OpenPaw |
|---|---|
| PyPI `openpaw` | **taken**: a personal AI-assistant package |
| GitHub organisation `OpenPaw` | **exists**: a robotics engineering organisation |
| GitHub repositories | about 11 recently active repositories with the name, mostly AI-agent projects |
| npm `openpaw` | free |

Conclusion: a clash in the same ecosystem this project is moving into (AI agents, MCP), so it is
unsuitable as a public name.

**Chosen: `localpaw`.** Candidates checked the same way (PyPI, npm, GitHub account, repositories named exactly; DNS shows
whether a domain has name servers, which is a hint, not proof of availability):

| Candidate | PyPI | npm | GitHub account | Exact-name repos* | Domains with no name servers |
|---|---|---|---|---|---|
| `localpaw` | free | free | none | 0 | .org .io .dev .app (`.com` is parked) |
| `hearthpaw` | free | free | none | 2 | .io .dev .app (`.com`, `.org` registered) |
| `pawmesh` | free | free | organisation exists, 0 repos | 0 | .org .io .dev .app (`.com` is parked) |
| `pawgate` | free | free | user exists | 1 | not checked |
| `pawbridge`, `pawlink`, `pawport`, `pawhaven` | free | free | exist | 17, 62, 21, 64 | not checked: crowded |

\* Counted from the first 100 GitHub search results, so approximate.

Still open before any **Stage C** step (repository rename, organisation, domains, package names), and
not needed for the text rename: search trademark registers in the relevant classes and
jurisdictions for the shortlist, confirm the name does not collide with a pet-device manufacturer
(the project must never look like it speaks for one), and say the name aloud next to "Home Assistant"
and "PetKit" to check it reads clearly as an independent project.

## Frozen identifiers (until 3.0.0)

**Update:** release 3.0.0 renamed the slug, image, package, topic root and compose service in one step (see
"Stage D design" below). The table is what each identifier was, and why it was frozen; the entity unique ids,
data file names and device-facing names in it are still frozen.

None of these change as part of the rename. Each is user state: something an installation, a Home
Assistant database, an automation or a script already depends on.

| Identifier | Value today | Why it is frozen |
|---|---|---|
| Python package | `petkit_local` | Imports, entry point `python -m petkit_local.main`, the Docker image's start command |
| Add-on slug | `petkitlocal` (`addon/config.yaml`) | Home Assistant derives the add-on's identity, data directory and backups from it; a new slug is a different add-on with empty data |
| Container image | `ghcr.io/eduardoribeiro/petkit-local` | Installed add-ons and compose files pull it by name |
| Compose service and container | `petkit-local` | Operators' scripts and logs refer to it |
| GitHub repository and URLs | now `eduardoribeiro/localpaw` (renamed 2026-12-06 from `petkit-home`; GitHub redirects the old URL) | Add-on `url`, links in issues and docs |
| MQTT topics | `petkit-local/{id}/state`, `/cmd/{suffix}`, `/event/{suffix}`, `petkit-local/pet/...`, availability | Home Assistant entities and automations subscribe to them |
| HA unique ids and device identifiers | `petkit_{id}_{suffix}`, `petkit_{id}` | Changing one orphans a live entity and its history |
| HA entity keys | every `EntityDef.key` | Entity keys are user state (AGENTS.md); pinned by a test against 729 discovery configs |
| Device manufacturer | `"PetKit"` in discovery | It names who made the device, not this project |
| Storage paths | `/data/petkit.db`, `devices.json`, `ble_devices.json`, captures, media | Existing data lives there |
| Device-facing endpoints and topics | `/6/...`, Aliyun-shaped MQTT topics | Dictated by the firmware |
| API paths | `/api/...`, `/api/v2/...` | Scripts and the front end; v2 is versioned (ADR-0009) |
| Options and flags | `mqtt_strict_auth`, `--no-ha`, and the rest of `config.yaml` options | Operators' configuration |

## What changes, and what stays PetKit

**Changed in Stage B** (user-facing text only; the old product name was "PetKit Home"):

| Where | Today |
|---|---|
| `addon/config.yaml` | `name: "PetKit Home"`, `panel_title: "PetKit Home"` |
| `repository.yaml` | `name: "PetKit Home Add-ons"` |
| `README.md`, `addon/README.md`, `addon/DOCS.md` | title and body text |
| Panel | `<title>` and heading in `web/templates/index.html`, the stylesheet header comment |
| CLI and log | `main/cli.py` description, the `Starting PetKit Home` log line |
| Website | `website/index.html` title, description and wordmark (built from HTML text) |
| Design doc | `DESIGN.md` |
| Test | the `"PetKit Home" in text` assertion in `tests/test_panel.py` |
| Internal docs | "OpenPaw" codename in `docs/`, `ARCHITECTURE.md`, `AGENTS.md`, `TODO.md`, ADRs |

**Does not change:**
- **Logos.** The logo files (`addon/logo.png`, `addon/icon.png`, and both `logo.svg` copies) are a
  pictorial mark with no text, so they need no change. The website's wordmark is HTML text.
- **"PetKit" as the device maker.** The project supports PetKit devices; documents keep saying so.
- **Attribution.** The README keeps crediting alex-so-3/petkit-local, the project this one forked, and every
  contributor and reference credit. A rename adds a name; it removes no attribution (brief section 24).
- **Honest scope.** Text must not imply support that does not exist. Until another manufacturer
  ships, LocalPaw is described as supporting PetKit devices, with other manufacturers as planned.

The README's first lines should read, in substance: "LocalPaw (formerly PetKit Home) is an independent
fork of PetKit Local that ...", so existing users recognise it.

## Staged plan

1. **Stage A.** Plan and name check; name chosen by the owner. Done.
2. **Stage B: user-facing text. Done in this change.** One PR changed exactly the places in the table above, added the
   "formerly PetKit Home" line, and updated the internal docs' codename. `tests/test_branding.py` fails if an old
   name appears in a user-facing file without the "formerly" context. No identifier changed. Releases as a
   minor version, with its own version-bump PR.
3. **Stage C, external names. Repository rename done 2026-12-06; the rest are owner actions (below).** Renaming the GitHub repository
   (GitHub redirects the old URL; the add-on `url` and the README links then move), creating an
   organisation, registering domains and reserving package names. Each is its own decision.
4. **Stage D, only if ever needed: identifiers.** Moving the add-on slug, image name, MQTT topics or
   storage paths. Not planned. Each would need a migration with a tested rollback: a **new slug is a
   new add-on**, so it would need an export/import of `/data` and a documented restore; **topics** would be
   published under both names for a stated period before the old ones stop; **unique ids** are never
   changed, because HA would orphan the entities.

## Rollback

Stage B is text only: reverting the PR restores the old name, and nothing stored depends on it. Home
Assistant keys the add-on by slug, so a display-name change does not affect installed instances, their
data or their backups. A Stage C or D step must ship its own rollback before it is approved.

## Open questions

- The public name (see the clearance table), and whether the website's "petkit<span>home</span>"
  wordmark should be redesigned as text or replaced by a mark-only header.
- Whether the repository rename (Stage C) is wanted at all: GitHub's redirect makes it cheap, but the
  image name `petkit-local` and the slug would still carry the old names.
- Whether the add-on store listing needs a release note explaining the new display name.

## Stage C record (2026-12-06)

Decisions (owner): rename the repository in place to **`eduardoribeiro/localpaw`**; no organisation
for now; register a domain and reserve the package names; the user-state identifiers move later in
one breaking release, designed after the interface redesign (see TODO).

Done: the repository was renamed (open PRs and issues came with it; the old URL redirects). The
add-on `url`, `repository.yaml`, README, CONTRIBUTING, SECURITY, the website and the docs now use the
new URL. The container image stays `ghcr.io/eduardoribeiro/petkit-local` (frozen above); the release
workflow reads it from `addon/config.yaml`, so it is unaffected. `prune-packages.yml` derives the
package name from the repository name, which did not match the image before the rename either;
it is a tracked fix in TODO.

Owner actions, not done by this project (each is a purchase or an account step):

| Item | Status | Notes |
|---|---|---|
| Domain | **registered 2026-12-06** | `localpaw.eu` and `localpaw.casa` (the owner's registrar; propagation was still in progress, `.eu` resolved first). Point the website at one and record which here. |
| PyPI and npm `localpaw` | **not needed** | No Python or npm package is planned: LocalPaw ships as a container image, and the long-term direction is Rust. Free on 2026-12-04; reserve only if that changes. |
| crates.io `localpaw` | optional, later | Free on 2026-12-06. Reserve when a Rust crate is about to be published, not before. |
| Trademark and manufacturer-clash review | **not done, known risk** | No register was searched. Confirm the name does not suggest a pet-device maker speaks for it. |
| Organisation | not wanted now | A transfer can happen later; GitHub redirects it too. |

## Stage D design: moving the add-on slug and the image (proposed, 2026-12-06)

The owner wants the add-on slug and the container image renamed, and the project's identifiers
separated from the upstream it forked (`alex-so-3/petkit-local`), as part of the single breaking
release decided on 2026-12-06. This is the design that release has to meet. Nothing here is built.

**What actually conflicts with upstream, and what does not.**
- The image names do not collide on the registry: `ghcr.io/eduardoribeiro/petkit-local` and
  `ghcr.io/alex-so-3/petkit-local` have different owners. The add-on slugs do not collide in Home
  Assistant either: it prefixes a slug with a hash of the repository URL.
- What does collide, if someone runs both against one Home Assistant: the same device ports (80,
  443, 9000, 1883), the MQTT topics `petkit-local/...`, and the discovery ids `petkit_{id}_{key}`.
  Beyond that, the shared name is a confusion problem for users and issue reports.
- A rename of the **Python package** (`petkit_local` to `localpaw`) has a cost: upstream diffs
  name `petkit_local/...` paths, so a port stops being a cherry-pick and stays a manual read-and-port.
  That is already how upstream work is done here, but it should be a conscious choice.

**Why the slug cannot just change in `addon/config.yaml`.** Home Assistant keys an add-on's data,
options and backups by slug. Changing it in place makes the old add-on vanish from the repository
(installed copies get no update path) and the new one install with an empty `/data`. Nothing running in
the old add-on can reach the new one's data, and a Supervisor backup restores only under its own slug.

**Decision (owner, 2026-12-06): one release, no transition period.** Only the owner runs this
today and has no automations on the topics, so the gradual two-add-on path below is not needed. The
single breaking release renames, in one go:
- the add-on slug to `localpaw` and the image to `ghcr.io/eduardoribeiro/localpaw`;
- the MQTT topic root from `petkit-local/` to `localpaw/` (no dual publishing);
- the Python package from `petkit_local` to `localpaw`, the CLI, environment names and the compose
  service. The accepted cost is that upstream diffs no longer apply by path and stay manual ports.

Entity unique ids and discovery ids (`petkit_{id}_{key}`) are kept: they name the manufacturer's
devices rather than this project, they carry the history Home Assistant holds, and renaming them gains
nothing. Changing them later is a separate decision.

**Moving your data (release 3.0.0).** The new add-on starts with an empty `/data`, so you hand it the old
data through the shared folder, and it imports that at its first start (`localpaw/main/migrate.py`). You need
only the Home Assistant UI and a way to put files in `/share` (the Samba share add-on, or `scp` to the SSH
add-on). No host access and no Protection mode change.

What travels: `devices.json`, `ble_devices.json`, `petkit.db` (history), the pet mugshots (`faces/`),
`settings_overrides.json` (the settings you changed in the panel, including proxy and capture switches),
`proxy_upstream.json` and `bucket_aes_key.txt` (the key the devices encrypt uploaded media with; without it a
new one is generated and earlier uploads cannot be decrypted). What does not: the add-on **options** (re-enter them; the old values are in the backup's
`data/options.json`, or in the old add-on's Configuration, in YAML view), certificates and thumbnails (regenerated), captures and device logs.
The media folder (`/media/petkit`) is shared by both add-ons and stays where it is.

1. **Back up.** Settings, System, Backups: take a full backup. Keep it until everything works.
2. **Note the old add-on's options** (Configuration, three-dot menu, Edit in YAML) and **stop the add-on**.
   Stopping lets it close its database cleanly, so the copy is consistent.
3. **Get its data out.** Create a *partial* backup containing only the old add-on, and download the `.tar`.
   On your computer: `tar xf <backup>.tar`, then extract the add-on's archive inside (named like
   `<something>_petkitlocal.tar.gz`; check with `ls`) and open its `data/` folder. You should see
   `devices.json` and `petkit.db` there. If you do not, stop here and ask.
4. **Put it in the shared folder.** Create `/share/localpaw-migration/` on Home Assistant and put the files
   from that `data/` folder in it (or the `data` folder itself; both layouts are accepted).
5. **Check before you delete anything:** `/share/localpaw-migration/devices.json` exists, and you still have
   the backup file. Then uninstall the old add-on (this deletes its data inside Home Assistant).
6. **Install LocalPaw** from the same repository (refresh the add-on store; if it does not appear, remove and
   re-add the repository URL), enter the options from step 2, and start it. The log says
   `Imported the old installation's data from /share/localpaw-migration`, and lists what.
7. **Check:** every device reconnects (the Devices page shows them online), the history is there, pets and
   Bluetooth accessories are present, and the Home Assistant entities are back. Home Assistant re-reads the
   discovery configs by itself because the topics changed; entity ids and history are unchanged.
8. **Delete `/share/localpaw-migration/`**: it holds device credentials. Anything the import replaced is in
   `/data/pre-import/` inside the add-on.
9. **Optional clean-up:** the old retained messages under `petkit-local/...` stay on your MQTT broker and do
   no harm; clear them with your broker's tools if they bother you.

**Rollback.** Nothing in the old data is modified by any step. If the new add-on misbehaves, uninstall it and
restore the partial backup from step 3 (Settings, System, Backups, restore only the old add-on, from the
version before 3.0.0). The old image stays published.

## Alternative kept for later: a gradual transition (not chosen now)

**Path (use this if people other than the owner have installed by then):**
1. **One transition period with two add-ons in the repository.** The existing `addon/` stays, as the
   deprecated "LocalPaw (legacy id)", and a new directory carries the new slug and the new image
   `ghcr.io/eduardoribeiro/localpaw`. Both are built and published by CI; the old one keeps its image
   name and receives only migration and critical fixes.
2. **A final release of the old add-on** that maps the Supervisor's shared folder (`map: share:rw`) and,
   from the panel, writes an export of everything it owns to `/share/localpaw-migration/`: `devices.json`,
   `ble_devices.json`, the SQLite database, pet records and photos, settings. It contains credentials, so
   the folder is created `0700`, and the panel says so and offers to delete it afterwards.
3. **The new add-on imports on first start** when its own `/data` is empty and the migration folder
   exists, after a backup of what it is about to overwrite and a version check of the export. It never
   overwrites existing data. Importing is idempotent and reports what it did.
4. **The user's steps, from the old add-on's panel:** install the new add-on, stop the old one (they
   share the device ports), start the new one, check devices reconnect, uninstall the old one. The
   devices need no change: they keep calling the same Home Assistant address and ports.
5. **Topics and ids.** Entity unique ids and discovery ids (`petkit_{id}_{key}`) never change, so Home
   Assistant keeps every entity and its history. The MQTT topic root is the one decision still open:
   keep `petkit-local/...` (no automation breaks, but the old name stays in every user's setup) or
   publish under a new root alongside the old for a stated period, as Stage D already says.
6. **Rollback.** The old add-on and its data stay untouched until the user uninstalls it; the import only
   reads. Starting the old add-on again and stopping the new one restores the previous state.

**Decided above:** topic root, Python package and the new slug. **Still open:** when the release happens (after the
interface redesign, as agreed) and whether anyone else has installed by then.
**Acceptance:** an install with real devices, history, pets and BLE accessories migrates with every
device reconnecting, every HA entity and its history intact, and a tested rollback.
