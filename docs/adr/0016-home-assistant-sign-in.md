# ADR-0016: Sign in to the panel and MCP through Home Assistant

Status: **proposed** (2026-12-10). Ticket LPW-151. Supersedes the token-only part of
[ADR-0011](0011-optional-panel-authentication.md) for installs that run with Home Assistant. ADR-0011's
token mode stays, as the fallback when Home Assistant is absent.

## Context

ADR-0011 added optional panel authentication with a bearer token, a session cookie for browsers and
`panel_auth: off` by default. It explicitly rejected "rely only on Home Assistant", because standalone
and HA Container/Core users are first-class.

Two things have changed since:

- **LocalPaw usually runs as a Home Assistant add-on (now called an app).** There, the panel is reached
  through Home Assistant Ingress, and the user is already signed in to Home Assistant. A second password
  is friction that adds nothing.
- **The MCP server (ADR-0010) needs a credential for any network transport.** Its write tiers must be
  limited to people who may change the installation. Home Assistant already has users, roles and tokens.

The project is still Home Assistant first. Other smart-home platforms (OpenHAB and others) are future
work, so the sign-in code must go through a provider interface rather than being written into the panel.

**Principle:** when LocalPaw runs as a Home Assistant app, everything it needs from Home Assistant is
derived from Home Assistant. The user configures nothing. Outside that ecosystem, the operator sets each
address explicitly. This is already how the MQTT broker is found in add-on mode (`config.py`, the
Supervisor's `services/mqtt`).

## Decision

1. **Under the add-on (verified add-on mode), the panel is reached only through Ingress.** The Supervisor's
   address is the only remote address the panel accepts. Ingress has already signed the user in, so no
   second login is shown. The user does not see a LocalPaw password. Device routes, the bucket and the
   broker are unchanged.
2. **Standalone with Home Assistant configured uses Home Assistant's OAuth2 login flow.** LocalPaw sends
   the browser to Home Assistant's authorisation endpoint. Home Assistant returns an authorisation code,
   LocalPaw exchanges it for an access token, checks the user, and sets its own `HttpOnly`,
   `SameSite=Strict` session cookie, as ADR-0011 already does. Home Assistant's token is never stored in
   the browser.
3. **Only Home Assistant administrators may use the panel.** A non-admin Home Assistant user is refused
   with a plain message. The check runs on every session, not only at login, so a user whose admin role is
   removed loses access when the session next checks.
4. **Session lifetime follows Home Assistant.** Home Assistant's access token is short (about 30 minutes)
   and refreshed from a long-lived refresh token; the user signs in again only after that refresh token is
   revoked. LocalPaw's session refreshes the same way, so a user never sees a timeout that Home Assistant
   would not show, and an admin removed in Home Assistant loses access at the next refresh.
5. **Addresses are derived in the app, and set by hand elsewhere:**
   - **As an app:** the Home Assistant API and the MQTT broker come from the Supervisor (`http://supervisor/core`
     with the Supervisor token, and `services/mqtt`). The user sets nothing.
   - **Outside the app:** the operator sets `ha_url` (where LocalPaw calls Home Assistant) and the MQTT host
     separately. The OAuth login also needs the address the **browser** uses for Home Assistant, which can
     differ from `ha_url` (for example a TLS domain in front of an internal address). That public address is
     a separate setting, not inferred.
   - **MQTT provided by a Home Assistant app** (such as the Mosquitto app) when LocalPaw runs outside the
     Supervisor: an explicit flag tells LocalPaw that the broker depends on Home Assistant, so it is
     reached and authorised the same way as Home Assistant itself.
6. **Token-only mode remains** (ADR-0011's `panel_token`) for installs without Home Assistant: `--no-ha`,
   Home Assistant Container/Core without a reachable instance, or an explicit operator choice. It is still
   off by default and still never settable from the panel.
7. **MCP over HTTP** authenticates in the same way. The HTTP transport accepts a Home Assistant access
   token, checked against Home Assistant, and applies the admin rule. Its read tiers need admin too. The
   local stdio server needs no authentication, since it is a process on the same host.
8. **A provider interface** (`web/auth.py`) with `ingress`, `home_assistant` and `token` providers. Other
   platforms later add a provider; no caller changes.

## Mechanics to verify before implementation (not assumed)

- Home Assistant's OAuth2 endpoints (`/auth/authorize`, `/auth/token`), the `client_id` rules (it must match
  the URL LocalPaw is served from) and the redirect-URI rules for a non-app client.
- The access and refresh token lifetimes Home Assistant actually issues, and how the refresh behaves.
- How LocalPaw reads the user and their admin flag: `GET /api/` for validity, and the WebSocket
  `auth/current_user` (`is_admin`) for the role. Both need a test against a real Home Assistant.
- Which identity headers Ingress sends. They must not be trusted outside verified add-on mode.
- That the Supervisor exposes the Home Assistant API URL to an app in the form assumed above.

## Considered alternatives

| Option | Why not (or why) |
|---|---|
| Keep the bearer token for everyone | Asks an add-on user for a second password, and the MCP write tiers would still need a separate role model. |
| Home Assistant login on the direct port too | Rejected by the owner: the panel is reached only through Ingress under the add-on. |
| Any Home Assistant user, not only admins | Captures, settings and device controls are admin actions in Home Assistant. Non-admins can still see the entities. |
| Trust the Supervisor address alone | Already the case for Ingress; not enough on its own for standalone use, and it does not identify the user. |
| OIDC or an external identity provider | A new dependency and network requirement for a local-first project; the Home Assistant flow already exists. |
| One `ha_url` setting for both internal and browser addresses | The browser may reach Home Assistant at a different address than LocalPaw does; one value cannot serve both. |

## Consequences

- A new `web/auth` provider, the OAuth2 callback route, a refresh step and a small admin check. Every panel
  route still goes through one authentication check (the router enumeration test from ADR-0011 stays).
- In add-on mode, a direct connection to the panel port is refused for panel routes, which changes what
  ADR-0011 said about port access. Anyone who used the direct port must go through Ingress.
- MCP Tier 3 writes become possible only once the Home Assistant admin check is in place, which is the
  stated precondition in ADR-0010.

## Compatibility

`panel_auth: off` stays the default for standalone installs, and existing add-on installs keep working
through Ingress with no change for the user. Token mode keeps its current behaviour. Nothing renames an
identifier, topic, path or entity.

## Open decisions

- The exact setting names outside the app (`ha_url`, the browser-facing URL, the MQTT-by-HA flag). The
  decisions are the separation and the derivation, not the names.
