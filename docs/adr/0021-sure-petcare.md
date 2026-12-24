# ADR-0021: Sure Petcare

Status: **proposed** (2026-12-24). Ticket LPW-211, milestone "ADR-0021 Sure Petcare". Research only: nothing is built
and nothing here is decided beyond the order of work.

## Context

Sure Petcare (SureFlap) sells a hub and children that talk to it: a pet door, a cat flap, a microchip feeder, a
feeder lite and the Felaqua (Poseidon) water bowl. Like the PetKit and Petlibro devices they depend on a vendor cloud.

[PetHubLocal](https://github.com/pethublocal) already replaces that cloud: it answers the hub's MQTT connection to
`hub.api.surehub.io`, decodes the hub's messages and publishes Home Assistant entities. It is close to LocalPaw's own
method, has been run against real devices, and publishes its register map, enums and sample captures. The master spec
lists it as Phase 5 (P5.1 review it and the hub/child identity; P5.2 implement only after separate approval).

Its licence is stated twice and differently: the `LICENSE` file is MIT, `pyproject.toml` says GPLv3. LocalPaw is
GPLv3, so either lets us reuse it with credit, but the inconsistency should be settled with its maintainers.

## Decision

Only the order of work is decided now:

1. **Not yet.** Petlibro is closed first, then Tuya and generic protocols (master spec Phase 6), then Sure Petcare.
2. **Research before design.** LPW-211 reads PetHubLocal's messages, enums and samples and answers: how the hub reaches
   us (ADR-0014 DNS redirection, its TLS and certificate requirements), how a child is addressed through the hub,
   which messages are confirmed on hardware, what is observable and writable, and how a microchip maps to a LocalPaw
   pet (`links_json`, manufacturer `surepet`, as ADR-0013 did for Petlibro tags).
3. **PetHubLocal is the source of truth for the protocol**, as Petlibro Local was for Petlibro: reuse and port its
   tested knowledge rather than rediscover it, with credit in file headers, `THIRD_PARTY.md` and commit messages.
4. **Same rules as any manufacturer.** A new `manufacturers/surepet/` package, graded protocol knowledge, history in
   the shared store, unverified semantics never turned into counts, HA entities through the shared discovery, and
   existing identifiers untouched (ADR-0009).

This ADR is accepted or rejected when LPW-211 finishes, with the first slice's Story tickets.

## Consequences

- Nothing changes in the code today. The milestone and ticket exist so the work is not forgotten.
- No Sure Petcare hardware is owned here, so every behaviour starts `reported` and stays hardware-gated.
- A hub is a parent with children, like a PetKit parent with Bluetooth accessories: the identity model may reuse
  ADR-0012/0015's parent-and-child shape, to be confirmed by the research.

## Rejected

- **Writing it from the vendor's cloud API.** The point is to leave the cloud.
- **Starting before Petlibro and Tuya are closed.** The owner's order; each new manufacturer should land complete.
