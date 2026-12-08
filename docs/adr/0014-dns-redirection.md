# ADR-0014 — DNS redirection: a rule registry, list exports and an optional DNS responder

Status: **proposed** (2026-12-08). Nothing is built. Epic LPW-118 in Plane; this record is LPW-119.

## Context

Pointing a device at LocalPaw today takes one of two things: Bluetooth provisioning (PetKit), or a change on the
network that only some owners can make — a DNS override at their own DNS server, or a router rule (DNAT, masquerade,
firewall) such as the one in [ADR-0013](0013-petlibro-transport.md). Most consumer routers can do neither, and the
names to override are scattered through `DOCS.md` and the protocol notes, by manufacturer and region.

The owner proposed (2026-12-08, a design draft written with Gemini) that LocalPaw itself carry that knowledge: each
enabled integration declares the names it needs redirected or blocked, LocalPaw publishes them in the formats
common DNS servers read, and, for a network with no DNS server of its own, LocalPaw can optionally answer DNS
itself and show which device asked for which name. This record adopts that direction and corrects the draft where
LocalPaw already knows better.

## Decision

1. **One rule registry, filled by the enabled integrations** (LPW-120). A rule is a name (exact, or a suffix
   covering a whole domain), an action (`redirect` or `block`), the owning integration, **the port the device will
   dial**, a reason in words, a grade (`confirmed`, `reported`, `inferred`) with its evidence, and an optional
   block style (`0.0.0.0` or `NXDOMAIN`). Names are lower-cased with the trailing dot removed; an exact match wins
   over the longest suffix. When two integrations disagree on a name, `redirect` wins and the conflict is logged.
   Pure code, nothing listens.
2. **A redirect is published only when LocalPaw really serves that port on the advertised address.** This is the
   main correction to the draft. DNS names a host, never a port, and a Petlibro device dials 1883, which on Home
   Assistant OS is Mosquitto's. That is exactly what happened on the owner's Dockstream (ADR-0013): a DNS override
   sent it to Mosquitto, and it also stopped the router redirect from ever seeing the traffic. A redirect to the
   wrong listener is worse than none, so such a rule is withheld, and the exports and the panel say why (for
   Petlibro: LocalPaw needs 1883 on that address, i.e. a dedicated address or Mosquitto moved off 1883).
3. **List exports** (LPW-121): a hosts file (exact names only; it says suffix rules need another form), an AdGuard
   Home list (`$dnsrewrite`), and dnsmasq `address=` lines (OpenWrt, UniFi, EdgeRouter, Pi-hole `dnsmasq.d`), each
   with an ETag. They are served where the LAN can reach them — the device HTTP port, under a path no device uses,
   registered before the catch-all — and carry **nothing private**: names, the advertised address, reasons, and the
   withheld rules as comments. The panel shows the same lists to copy.
4. **The advertised address** (LPW-122) comes from the LAN detection `api_url` already uses (the Supervisor's
   network information), is shown in Setup and can be overridden. If it is ambiguous (several interfaces,
   standalone Docker), no redirect is published and the panel asks; it is never guessed.
5. **An optional DNS responder, off by default** (LPW-123, TCP later in LPW-124). It answers a matched name
   locally and forwards everything else:
   - redirect: `A` with the advertised address, short TTL; `AAAA`, `HTTPS`, `SVCB` and other types answered empty,
     so a dual-stack device cannot go round it;
   - block: `0.0.0.0`/`::` or `NXDOMAIN`, per rule;
   - forward to **the upstreams the owner named**, in order, a short timeout each, then `SERVFAIL`. There is **no
     default public resolver**: LocalPaw sends queries only where its owner said (the rule `http/dns.py` already
     follows for proxy lookups), so the responder does not start without one;
   - an upstream that is LocalPaw itself is refused, and LocalPaw's own lookups (proxy mode, cloud fetch) never go
     through it, so a redirected name cannot loop back the way `http/dns.py` documents;
   - only private, loopback and link-local sources are answered; forwards in flight are capped; a malformed packet
     is dropped quietly;
   - a pure-Python parser, no C extension (the musl/armv7 wheel problem `http/dns.py` avoided);
   - port 53 as add-on ports `53/udp` and `53/tcp`, **unmapped by default** like `1883/tcp`, not host networking
     (which would change every other port mapping); a busy or forbidden port puts DNS in an error state and stops
     nothing else, like the Petlibro broker's port clash.
   - Configured from the panel's Setup, like proxy mode's resolver, not from new add-on options.
6. **Diagnostics** (LPW-125): per rule, the count, last time, last client and a bounded set of recent clients, in
   memory, from the responder or from a DNS server that forwards those names to LocalPaw. A rule for an online,
   enabled device with no hits gets a hint that the device ignores the network's DNS (a fixed resolver such as
   8.8.4.4, a cached address, or no lookup at all, as reported for one Petlibro feeder) and that a router redirect
   is needed. Client addresses stay behind the panel and its authentication.
7. **LocalPaw still never changes a router or a DNS record itself.** The owner subscribes a DNS server to a list,
   or points DHCP at the responder; nothing happens until they do.

## What DNS cannot do (said in the guides, LPW-126)

- Change a port (point 2).
- Catch a device that uses a fixed resolver, a cached address or a literal IP; a router redirect remains the answer.
- Move a Linux PetKit model on its own: they need HTTPS and are given their server by Bluetooth provisioning
  (`DOCS.md`, Networking). ESP32 models talk plain HTTP on port 80 and can be redirected.

## Not adopted from the draft

- **The Rust migration notes.** ADR-0001 keeps a Python modular monolith; nothing here is shaped for a rewrite.
- **Integrations LocalPaw does not have** (Tuya, Sure Petcare). The registry is open to any future integration.
- **Default public upstreams and host networking**, for the reasons above.

## Consequences

- The names each integration needs live in code, graded, and ship with releases, instead of in prose.
- An owner without a capable router gets a path that needs only a DNS server, or LocalPaw's own.
- A DNS responder is a single point of failure for whatever uses it; the guides recommend giving it only to an IoT
  network, or subscribing an existing DNS server to the lists instead.
- Rules move from `reported` to `confirmed` only on hardware (LPW-127): does each device use the DHCP resolver,
  how does it react to `0.0.0.0` against `NXDOMAIN`, is host port 53 free on Home Assistant OS, and does a query
  arrive with the device's own source address. Which names to block (firmware updates, telemetry) is researched
  and graded before any block rule ships (LPW-128).

## Order

Registry (LPW-120) and advertised address (LPW-122), then the list exports (LPW-121) — useful on their own to
anyone with Pi-hole or AdGuard Home — then the responder (LPW-123) and diagnostics (LPW-125), then TCP (LPW-124)
and the guides (LPW-126). Hardware checks (LPW-127) as each piece lands.
