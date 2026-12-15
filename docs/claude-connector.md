# Claude connector

Claude (the Claude phone and desktop apps, claude.ai, Claude Code) can use the house as one person, through an MCP endpoint at `/mcp` with the hub's own OAuth sign-in. It runs on a Claude subscription, not OpenAI credits. The built-in assistant, routine "ask the agent" steps and Siri still use OpenAI.

Code: `services/gateway/connector/` (sign-in, `/mcp`, the internet-facing listener), `services/agent/api/mcp_routes.py` (the tools), `components/settings/ClaudeConnectorSettings.tsx` (Settings → Connections → Claude). Tables `oauth_clients`, `mcp_connections` (migration `c3a8f1d6e2b4`).

## How Claude reaches the hub

- **Claude Code** on a computer on the tailnet: `https://<pi-host>.<tailnet>.ts.net:8000/mcp`. Nothing on the internet.
- **The Claude apps and claude.ai** call connectors from Anthropic's servers, not from the phone, so they need a public address: Tailscale Funnel on port 8443 (443 is Pi-hole's). Funnel forwards to the gateway's **separate public listener** (`connector/public.py`, port 8444, published only on the Pi's loopback). That listener has only six routes: the two discovery documents, client registration, the token exchange and `/mcp`. The app, the API, the login and the approval page don't exist on it, whatever Funnel is set to.
- The public listener runs only while `MCP_PUBLIC_URL` is set in `.env`.

## Sign-in

OAuth 2.1, authorization code with PKCE (S256 only), refresh tokens that rotate.

1. Claude finds `/.well-known/oauth-protected-resource` and `/.well-known/oauth-authorization-server`, then registers itself at `/oauth/register` (dynamic client registration).
2. It opens the **approval page**, `/oauth/authorize`, which is always on the tailnet address (port 8000), never the public one. Your phone or computer is on the tailnet; the internet never sees the hub's password form.
3. You sign in there (or are already signed in in that browser), tick any of health, calendar, to-do, and press Connect. The page sends you back to Claude with a one-time code.
4. Claude swaps the code at `/oauth/token` for an access token (1 hour) and a refresh token (30 days from its last use).

## What keeps it safe

- **Redirects:** a client may only register Claude's callback (`https://claude.ai/api/mcp/auth_callback` or the claude.com one) or, on the tailnet only, a loopback address on the computer (Claude Code). Every step checks the exact registered address. An unknown client or address gets an error page, never a redirect.
- **Registration grants nothing.** A person still has to sign in and approve. Unused registrations are deleted after a day; registrations are rate-limited (10 an hour per address, 60 in all).
- **Codes** are single-use (Redis `GETDEL`), last 2 minutes, and are bound to the client, the redirect and the PKCE challenge.
- **Tokens** are 256 random bits, stored only as SHA-256, with their own prefixes (`shmcp_…`), so the rest of the API never accepts them. A refresh token used twice (a copy is in someone else's hands) ends the connection.
- **The approval page** has no scripts, can't be framed, only accepts a form post carrying the hub's own `Origin`, and its hidden approval token is signed and lasts 10 minutes. Passwords typed there share the app login's rate limit.
- **Every `/mcp` request** checks the token, that it hasn't expired, that the account is active and hasn't signed out other devices since (`users.session_version`), and that it may use the assistant (members need the `assistant` ability). Also: 30 wrong tokens a minute per address and nothing more is looked up; 120 requests a minute per connection; 512 KB per request; a browser `Origin` other than Claude's is refused.
- **The agent** accepts `/mcp` only with the gateway's 2-minute token (`scope: "mcp"`), offers only the tools below, and drops any argument a tool's schema doesn't list (so nothing like `user_id` can be slipped in).
- **Health, calendar and to-do** are per connection, off unless ticked, and still need that area turned on for the person. The gateway checks the connection on *every* such call (the agent's cookie carries `conn`; `connector/core.area_granted`), so ending a connection stops it at once. The journal, photos and workout notes are never available, as for the built-in assistant.
- **It acts as the person**, through the gateway's normal routes: the same device grants, room access and routine ownership as the app.
- **History** records these actions with the cause `claude`.
- **Ending a connection:** Settings → Connections → Claude, "Sign out other devices", disabling the account, or 30 days unused.
- Never logged: tokens, codes, secrets, passwords, tool arguments or results. The public listener's access log shows only paths and addresses.

## Tools

Offered: `home_overview` (devices and state, rooms, who's home, weather, Spotify, and today's calendar and top to-do if given), `set_device_state`, `get_weather`, `spot_*` (if Spotify is linked), `rt_list`, `rt_format`, `rt_save`, `rt_enable`, `rt_run`, `rt_delete`; with health: `health_get`, `health_exercise`, `health_log`, `health_workout`; with calendar: `cal_*`; with to-do: `todo_*`.

Marked destructive, so Claude asks first: `rt_save`, `rt_delete`, `cal_update`, `cal_delete`, `todo_update`.

Kept out: accounts, tokens and access grants; pairing, renaming or removing devices, firmware, groups and Zigbee2MQTT settings; the home profile, residents and rooms; setting home/away; deleting history; the journal, photos, export and scale claims; the built-in assistant's chat, memory and web search; `health_exercise_save`.

## Turning it on

Each step that changes the Pi needs Aidan's OK.

1. Deploy, with migration `c3a8f1d6e2b4` (CLAUDE.md, Migrations). Both the agent and the gateway change: agent first.
2. **Claude Code first** (no internet exposure): `claude mcp add --transport http smart-home https://<pi-host>.<tailnet>.ts.net:8000/mcp`, then `/mcp` in Claude Code to sign in. The approval page opens in the browser.
3. **For the apps:** allow Funnel for the Pi in the Tailscale admin console, then on the Pi:
   - `sudo tailscale funnel --bg --https=8443 http://127.0.0.1:8444`
   - in `.env`: `MCP_PUBLIC_URL=https://<pi-host>.<tailnet>.ts.net:8443`, then `docker compose up -d gateway`.
   - Check from outside the tailnet (phone on mobile data with Tailscale off): `/.well-known/oauth-authorization-server` answers; `/`, `/api/devices` and `/oauth/authorize` are 404.
4. On claude.ai: Settings → Connectors → Add custom connector, URL `https://<pi-host>.<tailnet>.ts.net:8443/mcp`. It then shows up in the phone and desktop apps.

**Off the internet again:** `sudo tailscale funnel --https=8443 off` and empty `MCP_PUBLIC_URL`. Connections stay listed; Claude Code on the tailnet keeps working.

## Not verified yet

- That claude.ai accepts an approval page on a different address (port 8000) from its token endpoint (port 8443). If it doesn't, the approval page would have to move behind Funnel, protected another way.
- Whether Claude registers as a public client (`none`) or asks for a secret; both are supported.
- Claude Code may prefer a Client ID Metadata Document; the hub doesn't advertise support for it, so it should fall back to registration.
