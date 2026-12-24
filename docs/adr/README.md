# Architecture decision records

Short records of decisions behind the LocalPaw evolution of this repository. A record describes
the decision and its reason; the current implementation is described in `ARCHITECTURE.md`, and
work status lives in `TODO.md`. Status is `accepted` (in force), `proposed` (agreed direction,
not yet implemented) or `superseded`.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-python-modular-monolith.md) | Python modular monolith | accepted |
| [0002](0002-thin-petkit-adapter.md) | Thin adapter around existing PetKit code | accepted |
| [0003](0003-namespaced-device-identity.md) | Namespaced device identity | accepted |
| [0004](0004-event-and-reading-contracts.md) | Event and reading contracts | accepted |
| [0005](0005-additive-persistence-evolution.md) | Additive persistence evolution | accepted |
| [0006](0006-adapter-boundary-and-imports.md) | Adapter boundary and import rules | accepted |
| [0007](0007-three-mqtt-roles.md) | Three MQTT roles stay separate | accepted |
| [0008](0008-command-lifecycle-and-actuator-expiry.md) | Command lifecycle and actuator expiry | accepted |
| [0009](0009-backward-compatible-identifiers.md) | Backward-compatible identifiers | accepted |
| [0010](0010-mcp-server.md) | MCP server for agent diagnostics and issue registry | proposed |
| [0011](0011-optional-panel-authentication.md) | Optional panel authentication | proposed |
| [0012](0012-direct-ble-transport.md) | Direct Bluetooth transport for accessories | accepted, hardware-verified; amended by 0015 (a proxy shared with HA) |
| [0013](0013-petlibro-transport.md) | Petlibro: how the devices reach LocalPaw | accepted, hardware-verified on one Dockstream 2 Cordless |
| [0014](0014-dns-redirection.md) | DNS redirection: LocalPaw sets the rules for the devices you add | proposed |
| [0015](0015-bluetooth-routes.md) | Bluetooth accessories: through Home Assistant, the LocalPaw base, or the relay | proposed |
| [0016](0016-home-assistant-sign-in.md) | Sign in to the panel and MCP through Home Assistant | proposed; supersedes the token-only part of 0011 for installs with HA |
| [0017](0017-display-preferences-and-calibration.md) | Display preferences and portion calibration | proposed |
| [0018](0018-panel-design-system.md) | Panel design system | accepted |
| [0019](0019-notifications.md) | A notification layer shared by every manufacturer | proposed |
| [0020](0020-automated-releases.md) | Releases that cost a pull request nothing | proposed |
| [0021](0021-sure-petcare.md) | Sure Petcare | proposed; research only, after Petlibro and Tuya |
| [0022](0022-unified-pet-identity.md) | One pet, many identifiers (unified pet identity) | proposed |
