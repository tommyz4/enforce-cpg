# LinkedIn Bridge

A personal tool that lets an MCP client (e.g. Claude Code / Claude Desktop)
read and act on LinkedIn **through your own already-logged-in browser**, at a
deliberately slow, human pace.

It exists because there is no official LinkedIn API for the things people
actually want from an assistant — reading your inbox, searching jobs, opening a
profile, sending a DM. Those are only reachable by driving your own session. So
that is exactly what this does: a browser extension in *your* Chrome makes the
same private-API calls the LinkedIn web app makes, and relays the results to a
small local server that speaks MCP.

```
  Claude (MCP client)  ──stdio──▶  bridge/server.js  ──ws://127.0.0.1──▶  extension  ──▶  linkedin.com
        │                          (throttle + queue)    (your Chrome)      Voyager API (your cookies)
        └──────────────────────  results come back the same way  ◀──────────────────────┘
```

## ⚠️ Read this first

- **This automates your own account against LinkedIn's private API.** LinkedIn's
  User Agreement prohibits "bots or other automated methods" to access the
  service. Accounts *do* get restricted for automation. Use this at your own
  risk, for personal, low-volume, human-paced activity only. It is **not** a
  bulk-outreach or scraping tool, and the defaults are tuned to keep it that way.
- **It runs on your machine, in your normal browser.** A LinkedIn login from a
  datacenter/cloud IP trips a security checkpoint immediately, so this is
  designed for your everyday desktop Chrome/Chromium where you're already
  signed in. Do not try to run the extension's session from a server.
- **Writes are double-gated.** Sending a message requires both `confirm:true`
  from the caller *and* you physically pressing **Arm sending** in the extension
  popup (a 5-minute window). Nothing sends silently.

## What you get (MCP tools)

| Tool | Reads/Writes | Purpose |
|------|--------------|---------|
| `linkedin_status` | — | Connection, arm state, remaining request budget |
| `get_me` | read | Your own basic profile |
| `get_profile` | read | A member's profile by `/in/<publicId>` slug |
| `search_people` | read | People search by keywords |
| `search_jobs` | read | Job postings by keywords/location/remote |
| `get_job` | read | One job posting's full detail |
| `list_conversations` | read | Recent inbox threads |
| `get_conversation` | read | Messages in one thread |
| `send_message` | **write** | Reply into a thread (gated, see above) |

## Setup

### 1. Install the bridge dependencies

```bash
cd linkedin-bridge/bridge
npm install
```

### 2. Register the bridge with your MCP client

See `mcp-config-example.json`. For Claude Code:

```bash
claude mcp add linkedin-bridge -- node /absolute/path/to/linkedin-bridge/bridge/server.js
```

The bridge runs as a normal stdio MCP server; it *also* opens a localhost
WebSocket (default `127.0.0.1:8731`) that the extension connects to. It only
listens on loopback. For an extra check, set `LI_BRIDGE_TOKEN` to any string and
enter the same value in the extension popup.

### 3. Load the extension into Chrome

1. Open `chrome://extensions`, enable **Developer mode**.
2. **Load unpacked** → select the `linkedin-bridge/extension` folder.
3. Make sure you have a `linkedin.com` tab open and are logged in.
4. Click the extension icon → it should show **connected to bridge**. If not,
   check the host/port in the popup match the bridge, then **Save & reconnect**.

### 4. Try it

Ask your assistant:

- "Use `linkedin_status` — is the bridge connected?"
- "Search LinkedIn jobs for `staff data engineer` in `Amsterdam`, remote only."
- "Open the profile `williamhgates` and summarize their current role."
- "List my recent LinkedIn conversations."
- To send: first press **Arm sending** in the popup, then "Reply to
  conversation `<id>` with '…' and confirm."

## Pacing & anti-flag behavior

Everything flows through one serial queue in the bridge (never more than one
request in flight). Rate limiting is necessary but **not** what keeps an account
safe — machine-like regularity, 24/7 activity, and ignoring pushback are what
get accounts flagged. So the queue does four things beyond simple caps:

1. **Randomized pacing** — a random gap between every request.
2. **Burst control** — at most `burstMax` requests per rolling `burstWindow`, so
   a steady gap can't fire dozens back-to-back.
3. **Periodic long pauses** — roughly every Nth request takes a much longer
   "coffee break," breaking the metronome pattern.
4. **Circuit breaker** — the instant LinkedIn returns a rate-limit (`429`/`999`)
   or a challenge/auth-wall, *all* requests are refused for a cooldown. This is
   the most important one: backing off when LinkedIn pushes back is what keeps a
   throttle from becoming a flag. Breaker state shows up in `linkedin_status`.

Optionally, an **active-hours window** refuses requests outside set local hours
so nothing runs overnight.

Defaults (override via env — see `bridge/config.js`):

| Setting | Env var | Default |
|---------|---------|---------|
| Min/max delay between requests | `LI_MIN_DELAY_MS` / `LI_MAX_DELAY_MS` | 4s / 11s |
| Burst cap / window | `LI_BURST_MAX` / `LI_BURST_WINDOW_MS` | 8 per 2 min |
| Long pause: every Nth / min / max | `LI_LONG_PAUSE_EVERY` / `_MIN_MS` / `_MAX_MS` | 7th / 25s / 70s |
| Breaker cooldown | `LI_BREAKER_COOLDOWN_MS` | 15 min |
| Active hours (local, `start-end`) | `LI_ACTIVE_HOURS` | disabled (any time) |
| Reads per hour | `LI_READS_PER_HOUR` | 45 |
| Reads per day | `LI_READS_PER_DAY` | 250 |
| Writes per day | `LI_WRITES_PER_DAY` | 15 |

For your first desktop run, the shipped defaults are a sane, conservative
starting point. If you want to be extra cautious, lower `LI_READS_PER_HOUR` and
set e.g. `LI_ACTIVE_HOURS=8-23`. Raising these to run outreach at scale is
exactly what gets accounts flagged. Don't.

## When something stops working (endpoint tuning)

The private "Voyager" API is unversioned; LinkedIn rotates paths, query ids and
payloads without notice. **Every network call lives in one place:**
`extension/voyager.js`, inside `injectedVoyager()`. Each branch is tagged
`[stable-ish]` or `[fragile]`.

To retune a broken call:

1. On linkedin.com, open **DevTools → Network**, filter for `voyager`.
2. Do the action by hand (search a job, open a thread…).
3. Click the matching request; copy its URL, and for sends the **Request
   Payload**.
4. Update that branch in `injectedVoyager()`.

`search_jobs` and `search_people` are the most likely to need this — their
results also come back inside a `json.included[]` array whose shape shifts, so
the tools return the raw payload and let the assistant interpret it.

## Security notes

- The bridge binds to `127.0.0.1` only and rejects non-loopback sockets.
- Optional shared `LI_BRIDGE_TOKEN` gates which local client may connect.
- No credentials are stored anywhere — the extension reuses the browser's
  existing LinkedIn cookies; the bridge never sees them.
- The bridge writes logs to **stderr** only (stdout is the MCP channel).

## Layout

```
linkedin-bridge/
├── bridge/            # local MCP server + WebSocket relay (Node)
│   ├── server.js      # MCP stdio + ws server + serial throttled queue
│   ├── tools.js       # MCP tool catalog + arg validation + send gate
│   ├── throttle.js    # rolling-window rate limiter + pacing
│   ├── config.js      # all tunables (env-overridable)
│   └── package.json
├── extension/         # MV3 browser extension (your Chrome)
│   ├── manifest.json
│   ├── background.js  # ws client, reconnect, tab injection, arm gate
│   ├── voyager.js     # << the LinkedIn API calls live here (tune here) >>
│   ├── popup.html/js  # status + arm button + settings
└── mcp-config-example.json
```

## Status

v0.1 — plumbing (extension ⇄ bridge ⇄ MCP, throttling, arm gate, connection
status) is complete and self-contained. The Voyager endpoint shapes are
best-effort against a private API and may need the tuning step above.
