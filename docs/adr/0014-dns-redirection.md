# ADR-0014 — DNS redirection: LocalPaw sets the rules for the devices you add

Status: **proposed** (2026-12-08). Nothing is built. Epic LPW-118 in Plane; this record is LPW-119.

## Context

Pointing a device at LocalPaw today takes one of two things: Bluetooth provisioning (PetKit), or a change on the
network that only some owners can make. That change is either a DNS override at their own DNS server, or a router
rule (DNAT, masquerade, firewall) such as the one in [ADR-0013](0013-petlibro-transport.md). Most consumer routers
can do neither, and the names to override are scattered through `DOCS.md` and the protocol notes, by manufacturer
and region. The owner spent most of a day on the router rules for one fountain.

**The owner's goal (2026-12-08):** turn on the brand you own, add your devices, and LocalPaw sets the rules
itself, like a Pi-hole built in. A design draft written with Gemini changed that into "publish lists for your DNS
server; an optional responder for those without one". That keeps the rules out of LocalPaw's hands and leaves the
owner as the one who sets them. This record follows the owner's goal, keeps the parts of the draft that serve it,
and says plainly where DNS cannot get there alone.

## Decision

1. **LocalPaw runs its own small DNS server, and the rules in it come from what you added** (LPW-120, LPW-123).
   Each integration declares the names its devices dial, with the port, a reason and a grade (`confirmed`,
   `reported`, `inferred`). Turning on a brand and adding a device is what turns its rules on; there is nothing to
   type. Everything else is forwarded unchanged to the resolver the owner names. It is a small forwarder in
   LocalPaw's own process (a pure-Python parser, no C extension), not a bundled Pi-hole. Pi-hole is a whole product,
   with ad lists, its own DHCP and its own web interface, and would be a second thing to run, update and secure.
2. **The one step left to the owner is telling the network to use it**, once (LPW-129). In the router's DHCP
   settings, set LocalPaw as the DNS server, ideally only for the IoT network or only for the pet devices where the
   router allows that. Almost every router can do this, unlike NAT rules. The Add device wizard shows the step for
   the owner's router, then **checks it worked**: it waits until the device's own query arrives, and says so if it
   never does.
3. **The rules apply to the devices you added, not to the whole house** (LPW-130). The answer depends on who asked:
   the device gets LocalPaw's address, and a phone asking for the same name still gets the real cloud, so the
   manufacturer's app keeps working (PetKit devices and the PetKit app may share API names; to be verified). A
   device's address is learned when it is added. LocalPaw shows which addresses asked for that brand's names in the
   last few minutes and the owner picks theirs, or it is taken from the device's own connection once it arrives.
4. **If you already run AdGuard Home or Pi-hole, LocalPaw can set the rules there instead** (LPW-131). This is
   opt-in, through their own API, with an address and credentials the owner enters. LocalPaw adds the entries for the
   devices added, removes them when a device is forgotten, and touches only entries it created and labelled as its
   own. Nothing else in that server is changed.
5. **The same rules as lists**, for every other DNS server (LPW-121): hosts, AdGuard Home and dnsmasq formats, each
   with an ETag. They are served where the LAN can reach them, carrying nothing private (names, LocalPaw's address,
   reasons). This is the manual path, for owners who want it.
6. **A redirect is only made when LocalPaw actually answers on the port the device dials.** DNS names a host,
   never a port. A PetKit ESP32 device dials 80, which LocalPaw has, so its redirect works on its own. A Petlibro
   device dials 1883, which on Home Assistant OS belongs to Mosquitto. On the owner's Dockstream, a DNS override
   sent the device straight to Mosquitto, and also stopped the router rule from ever seeing its traffic
   (ADR-0013). So a Petlibro redirect is only made once LocalPaw has 1883 on its address. Without that, the wizard
   offers the choices and their cost instead of a redirect that cannot work: move Mosquitto's external port (any
   other LAN client of Mosquitto must follow), or keep the router rule (LPW-132).
7. **LocalPaw's address** (LPW-122) comes from the LAN detection `api_url` already uses. It is shown and can be
   overridden, and is never guessed when it is ambiguous.
8. **Safe by default.** Off until the owner turns it on in Setup. No default public resolver, because LocalPaw sends
   queries only where its owner said; that is the rule `http/dns.py` already follows. It answers only private,
   loopback and link-local sources. Forwards in flight are capped. LocalPaw's own lookups (proxy mode, cloud fetch)
   never go through its own rules, so they cannot loop back. Port 53 is an add-on port, `53/udp` and `53/tcp`, mapped
   by the owner, not host networking. A busy or forbidden port puts DNS in an error state and stops nothing else.
9. **It shows its work** (LPW-125). For each rule, the hits, the last time and the device that asked, behind the
   panel's login. A device that is online but never asks is ignoring the network's DNS: a fixed resolver such as
   8.8.4.4, a cached address, or no lookup at all, as reported for one Petlibro feeder. For that device the wizard
   falls back to the router-rule guide.
10. **LocalPaw never changes a router.** Router APIs differ by maker and a mistake there takes the whole house
   offline. LocalPaw changes only its own DNS server, or an AdGuard Home or Pi-hole the owner explicitly connected
   (point 4).

## What DNS cannot do (the wizard and guides say so, LPW-126)

- Change a port (point 6).
- Catch a device that uses a fixed resolver, a cached address or a literal IP; a router rule remains the answer, and
  the diagnostics say which device needs it.
- Move a Linux PetKit model on its own: they need HTTPS and are given their server by Bluetooth provisioning
  (`DOCS.md`, Networking).

## Risks

- **A DNS server is something the network depends on.** If LocalPaw is stopped (an update, a restart) and the whole
  house uses it, the whole house loses DNS. The wizard therefore recommends giving it only to the IoT network or
  the pet devices. Where the router can only set one DNS for everyone, the wizard says what a LocalPaw restart will
  do. A public secondary DNS is not a fix, because devices may use it at any time and skip the rules.
- Rules move from `reported` to `confirmed` only on hardware (LPW-127). Questions to answer: does each device use
  the DHCP resolver, how does it react to `0.0.0.0` against `NXDOMAIN`, is host port 53 free on Home Assistant OS,
  and does a query arrive with the device's own source address. Point 3 depends on that last one. Which names to
  block (firmware updates, telemetry) is researched and graded before any block rule ships (LPW-128).

## Not adopted from the draft

- **Lists as the main path.** They stay as the manual alternative (point 5).
- **Default public upstreams and host networking** (point 8).
- **The Rust migration notes.** ADR-0001 keeps a Python modular monolith.
- **Integrations LocalPaw does not have** (Tuya, Sure Petcare). The registry is open to any future integration.

## Order

1. Rule registry (LPW-120) and LocalPaw's address (LPW-122).
2. The DNS server with rules per device (LPW-123, LPW-130), diagnostics (LPW-125) and the wizard step (LPW-129).
   This is the path the owner asked for. PetKit ESP32 devices work end to end here.
3. The Petlibro port choice (LPW-132).
4. AdGuard Home and Pi-hole (LPW-131), then the lists (LPW-121), TCP (LPW-124) and the guides (LPW-126).

Hardware checks (LPW-127) as each piece lands.
