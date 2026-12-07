# Website and documentation plan

Status: **decided, not scheduled** (2026-12-07; the owner answered the open questions, see "Decisions"). Nothing here is built, and it waits: other work comes first. The site today is one
static page in `website/` (deployed to GitHub Pages by `.github/workflows/pages.yml` whenever `website/**`
changes). The owner has registered `localpaw.casa` and `localpaw.eu`; neither is wired up yet.

## Decisions (owner, 2026-12-07)

- **Technology:** Astro with Starlight (confirmed), reading the Markdown in this repository and deploying to
  GitHub Pages. See "Technology" for why.
- **Domains:** `localpaw.casa` is the primary; `localpaw.eu` redirects to it.
- **Timing:** not now. The owner has more important work first; this plan is recorded so it can start later
  without re-deciding anything.
- **Language:** English only to start; more languages later (structure the content so a translation can be
  added without moving files).
- **Roadmap:** curated from `TODO.md` and the plans, not a raw dump.
- **`docs/LocalPaw_Interactive.html` stays private:** it is a plan drawn from the architecture the owner
  wants to build, not a description of the product, and must not be published as one.
- **Pages may be missing on purpose:** a page for something not built yet does not exist until the feature
  lands. **Each release updates the website** with what it added (see "Release rule").
- **The owner connects the domains** to GitHub Pages (see "Connecting the domains").

## Goal

A website that lives alongside the existing landing page and answers, in this order:

1. **What is LocalPaw, and is it for me?** Features, what "local, cloud-free" means in practice.
2. **Will it work with my devices?** Brands and models, honestly graded.
3. **How do I install and use it?** Real documentation, not a README excerpt.
4. **Where is it going?** Plans and roadmap, including what is *not* built.
5. **How do I help?** Reporting a device, contributing, security contact.

The product principle applies to the site too: **say what is verified and what is not.** A page that
lists a model must carry its evidence grade, never a bare checkmark.

## Principles

- **One source of truth.** The repository already holds the facts: `docs/DEVICE_COMPATIBILITY.md`,
  `addon/CHANGELOG.md`, `addon/DOCS.md`, `TODO.md`, `docs/adr/`, `docs/LOCALPAW_MASTER_SPEC.md`. The site
  is built from them, not retyped, so it cannot drift. Pages that cannot be generated get a test or a CI
  check that fails when they fall behind (the pattern `tests/test_device_compatibility.py` already uses).
- **Static, no tracking.** No analytics, no cookies, no third-party scripts or fonts. A local-first
  project does not phone home from its own website. Works with JavaScript off.
- **Hosting stays GitHub Pages**, served from the custom domain(s); no new infrastructure to run.
- **Honest about independence.** Keep the trademark line the wizard already shows: LocalPaw is independent
  and not endorsed by PetKit or any other brand. Product photos and logos are used to identify products
  (see `docs/design/IMAGES.md`); a manufacturer that asks gets them removed.
- **Nothing outward-facing without the owner's approval.** Domain pointing, announcements and any
  analytics are the owner's decisions.
- **Accessible and light.** Semantic HTML, keyboard navigation, contrast in light and dark, small pages.

## Information architecture

```
/                       landing (the existing page, kept; links into everything below)
/features/              what it does, by area (see "Feature pages")
/devices/               supported brands and models (generated), one page per model
/brands/                PetKit today; Petlibro, Tuya as "planned", each with its honest status
/docs/                  documentation (see "Documentation")
/roadmap/               plans and what is not built (generated from TODO.md + the master spec)
/changelog/             every release (generated from addon/CHANGELOG.md)
/community/             report a device, contribute, security policy, code of conduct
/about/                 mission, independence statement, credits (the projects the payloads came from)
```

### Feature pages

One short page per area, each saying what works, what it needs, and its status:

- Local cloud for PetKit devices (HTTP and MQTT), nothing leaves your network by default.
- Home Assistant entities through MQTT discovery; also runs without Home Assistant.
- Event history, timelines, local media (playback, clips, snapshots) with local storage.
- Pets: profiles, photos, recognition links, weight where the devices report it.
- Bluetooth accessories: through a PetKit device (relay) or directly through an ESPHome Bluetooth
  proxy, with several proxies.
- The add-device wizard and the panel.
- Privacy and security model (what is stored, what is never sent, proxy mode and capture are opt-in).

### Devices and brands (generated)

- Built from `docs/DEVICE_COMPATIBILITY.md` into one page per model, with: product photo (from
  `addon/localpaw/web/static/devices/`), connection methods, **hardware status** using the catalogue's own
  vocabulary, what is known to be wrong, and how to help verify it.
- A filterable table (brand, kind, connection, status). Works without JavaScript (plain table first,
  filtering as enhancement).
- Models without evidence are listed as such, never promoted.
- Other brands appear only as "planned" with a link to the roadmap; no claim of support before an adapter
  exists (`docs/LOCALPAW_MASTER_SPEC.md`).

### Documentation

Organised by what the reader is trying to do, built from `addon/DOCS.md`, `docs/ADDING_A_DEVICE.md`,
`docs/MIGRATION.md` and the ADRs, then expanded:

1. **Get started:** install as a Home Assistant add-on; install with Docker or as a bare process (first-class
   paths, not afterthoughts); first device in ten minutes.
2. **Connect devices:** provisioning over Bluetooth, redirect/DNS, the Bluetooth-proxy path and its
   secrets (including the finding that another integration may already hold an accessory's secret).
3. **Use it:** the panel, Activity and History, Pets, media, schedules, Home Assistant entities.
4. **Configure:** every add-on option, retention, security (panel token, MQTT strict auth), proxy mode and
   capture.
5. **Troubleshoot:** the symptom-first guide, with the log lines to look for.
6. **Concepts:** how a device talks to LocalPaw (HTTP vs MQTT), event codes per device category,
   history and its uncertainty, why days are cut at local midnight.
7. **Contribute and reference:** report a new device (`ADDING_A_DEVICE.md`), architecture
   (`ARCHITECTURE.md`), the ADR index, API reference and the MCP server plan.

Conventions: every page states the version it was written for; a page describing something unverified
says so at the top.

### Roadmap page

Generated from the repository, not hand-maintained: released versions, in-progress work, and the open
backlog grouped by theme (devices, Bluetooth, panel, history, other manufacturers, MCP server, Rust
migration as a long-term direction). Distinguish **implemented**, **verified on hardware** and
**planned**, the way `TODO.md` does.

## Release rule

Once the site exists, **a release that adds or changes something users can see also updates the site in the
same PR**: the changelog page (generated), the docs page for the feature, and the device or brand page if a
model's status changed. A feature that is not in a release has no page (or a page marked `planned`, only on
the roadmap). The PR checklist gets one line for it, and the release-publishing workflow does not wait for
the site: the site deploys on its own path from `main`, so a docs-only change never forces a release (and a
release is never blocked by the site).

To keep that honest, every content page declares a status in its front matter:
`live` (shipped, in a released version, stated on the page), `preview` (merged, unreleased) or `planned`
(roadmap only, never a page of its own). CI fails if a page claims `live` for a version that has no tag.

## Technology

Decision: **Astro with Starlight.** It reads the Markdown already in this repository, outputs plain
static files for GitHub Pages, and gives search, navigation, dark mode and accessibility without writing
them. It is not a trade against React: Astro runs React components inside pages ("islands") where they
help (the device table's filtering, a roadmap view), and the existing landing page can stay as it is.

Why not a bare Vite + React project: it works on GitHub Pages too, but then the documentation shell
(sidebar, search, per-page navigation, Markdown rendering, link checking, a 404 that behaves under a
sub-path) is ours to build and maintain, for no gain in what readers see. It becomes the better choice only
if the site turns into an application (for example an in-browser configurator), which this plan does not
include. MkDocs Material is the Python-side alternative; it fits the repository's language but gives less
room for interactive pieces.

Decision criteria that apply to any of them: no runtime third-party requests, Markdown-first (the existing
docs need no rewrite), build time, and how easy a contributor can add a page.
- The existing `website/index.html` stays the landing page (moved or linked, not rewritten) so the current
  look is kept; the generator themes the rest to match (`docs/brand/`, colours from `DESIGN.md`).
- **Search:** client-side index built at deploy time (no external search service).
- **Generated pages:** a small script reads `DEVICE_COMPATIBILITY.md`, `CHANGELOG.md` and `TODO.md`
  and emits pages; it runs in CI, and a test fails if the catalogue and the generated output disagree.
- **Versioned docs:** start with "latest" and the version stated per page; add per-release docs only if
  breaking changes make it necessary.
- **CI:** build and link-check on every PR that touches `docs/`, `website/` or the source Markdown;
  deploy only from `main`. `pages.yml` already deploys on `website/**`; it will also need to trigger on
  the source Markdown paths once the site is built from them.

## Phases

Each phase is its own PR(s); a PR that changes only documentation or the site does not carry a version
bump or release (the add-on image does not contain the website).

1. **Decide and scaffold.** Pick the generator, move nothing yet, build the existing docs as a site in CI
   (no deploy), theme it, add the navigation shell. Output: a preview artifact.
2. **Content that exists.** Publish docs from `DOCS.md`, `ADDING_A_DEVICE.md`, `MIGRATION.md`, the ADR
   index and architecture, plus the changelog page. Mostly wiring, little new writing.
3. **Devices and brands.** Generate the device pages and table from the compatibility catalogue; photos;
   honest grades; "planned" brands.
4. **Features and roadmap.** Write the feature pages; generate the roadmap from TODO and the master spec.
5. **Domain.** Connect `localpaw.casa` and redirect `localpaw.eu` (see below), HTTPS, canonical URLs. Owner's action; the site must build
   with a configurable base path so it works both at `/localpaw/` and at a domain root.
6. **Polish.** Screenshots refreshed (the README ones are outdated), a short demo, `community` and `about`
   pages, a 404 that helps, accessibility and link audits.

## Connecting the domains

GitHub Pages serves **one custom domain per site**, so the two domains play different roles. This is the
owner's to do at the registrar and in the repository's settings; the steps are recorded here so nothing is
guessed. GitHub's own documentation ("Managing a custom domain for your GitHub Pages site") is the
authority and lists the current addresses; check it when doing this.

Today the site is `https://eduardoribeiro.github.io/localpaw/` (workflow-built, HTTPS enforced, no custom
domain).

1. **Primary domain: `localpaw.casa`**; `localpaw.eu` redirects to it (decided 2026-12-07).
2. **Verify the domain with GitHub first** (account Settings, Pages, Add a domain: a TXT record). This stops
   anyone else claiming it if the site is ever unpublished, and is worth doing before pointing anything.
3. **DNS at the registrar for the primary domain:**
   - the apex (`localpaw.casa`): the four GitHub Pages `A` records (and the matching `AAAA` records) from
     GitHub's documentation;
   - `www`: a `CNAME` to `eduardoribeiro.github.io`.
4. **In the repository:** Settings, Pages, Custom domain = the primary domain, then tick **Enforce HTTPS**
   once the certificate is issued (can take up to about an hour, sometimes longer). The site build must
   also output a `CNAME` file containing the domain, or the setting is lost on the next deploy.
5. **The other domain** cannot be a second Pages domain. Make it a redirect to the primary: the registrar's
   URL forwarding (permanent, 301, preserving the path if offered) is simplest; the alternative is a tiny
   separate repository whose only job is to redirect.
6. **Afterwards:** set the canonical URL in the site, update the `homepage` links in the repository and the
   README, and keep the `github.io` address working (it redirects to the custom domain automatically).

Order matters: verify, then DNS, then the setting, then HTTPS. Pointing DNS before the setting leaves the
domain answering with a GitHub 404 for a while.

## Open questions

Answered 2026-12-07 (see "Decisions"): technology (Astro Starlight), primary domain (`localpaw.casa`, with
`localpaw.eu` redirecting), language, roadmap curation, the interactive prototype, missing pages. Still open,
to settle when the work starts:

- **Curation:** which TODO themes appear on the public roadmap, and in what words (drafted in phase 4, reviewed
  by the owner before publishing).

## Not in scope here

Hosting the add-on's own panel online, user accounts, comments, analytics, a newsletter, or any claim of
support for a brand or model beyond its recorded evidence.
