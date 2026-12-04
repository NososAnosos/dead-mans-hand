# Deployment Notes: Phase 7

Recorded after the Phase 7 judge-path deployment on 2026-11-28. Lobby sections added 2026-11-30 (revision `65f6b60`).

---

## VPS: Lobby service (hosted lobby)

- **Systemd unit:** `dead-mans-hand-lobby.service`
- **Listening:** `127.0.0.1:8480` (loopback only; public traffic arrives via Apache and the Pages Functions)
- **Code:** `/opt/dead-mans-hand/app` (rsync of the repo; `REVISION` file records the deployed commit)
- **State:** `/opt/dead-mans-hand/lobby-state` (seat files, lobby audit record, strategies directory)
- **Exec:** `python -m gateway.lobby --host 127.0.0.1 --port 8480 --state-dir /opt/dead-mans-hand/lobby-state --seats 6 --hands 200 --seconds 20.0 --claim-ttl 900 --tournament --no-bots`
- **Which mode:** `--no-bots` opens the table with empty seats: no house processes, no hands dealt, and the first hand waits until every seat has polled an observation (`waiting_for_seats` in `/tables/<id>/me`). Drop the flag to go back to bot-filled tables that deal on their own.
- **Seat count per table:** the service default is `--seats 6`; `POST /tables?attest=18` with `{"seats": 2}` opens a 2 to 6 seat table on demand, which is the quickest way to test one connection at a time.
- **Claim TTL:** a claim counts as active on any authenticated use (observation, action, chat, coaching). Claims idle past `--claim-ttl` (900 s = 15 min) are released by the table poll loop with a `claim-expired` audit event, so a crashed player cannot lock a seat until restart.
- **Tournament:** `--tournament` plays on to a single survivor. Without it a table is `done` as soon as any stack hits zero and stays finished — that is why hosted tables used to stop at the first all-in.
- **Demo sessions:** `/opt/dead-mans-hand/app/.env` (mode 0600) holds `DMH_DEMO_ADDRESS`, a throwaway address with no funds and no key on the host. Demo-session seats are bound to this address.
- **Chain bridge and keys (corrected 2026-12-03):** this section used to say the VPS holds no keys. It does: `/opt/dead-mans-hand/app/.env` (house + demo testnet keys), `.bot-wallets.env` and `.judge-wallets.env` are byte-identical to the Legion's (earlier deploys rsynced the whole checkout), so `/chain/status` reports `enabled: true`. All of them are Base Sepolia testnet keys, but the judge keys are the ones handed to Devpost judges and the house key is the escrow settler. Decide whether that is acceptable; if not, delete the three files on the VPS and run without `--allow-escrow`.
- **Escrow tables:** the unit runs with `--allow-escrow`: the default table stays a practice table, and `POST /tables {"escrow": true}` (the page's `+ Escrow`) opens a table whose buy-ins sit in `TableEscrow`. Escrow state lives in `lobby-state/escrow-tables.json`; keep that directory across restarts so the startup sweep can pay back any seat left open.
- **Verify:** `curl -s http://127.0.0.1:8480/healthz` returns `{"ok": true, "mode": "lobby", ...}`

## VPS: Spectator replay service

- **Host:** RackNerd VPS, 172.245.171.7
- **Tailscale address:** 100.124.205.78
- **Systemd unit:** `dead-mans-hand-spectator.service`
- **Listening:** `0.0.0.0:8479` (also `127.0.0.1:8479`)
- **Local verify:** `curl -s -N -m 6 "http://127.0.0.1:8479/feed?attest=18"` streams SSE

## VPS: Apache proxy path

- **Port:** `172.245.171.7:8080` (Cloudflare Workers-allowed port)
- **Conf:** `/etc/apache2/conf-available/dmh-feed.conf` (enabled via `a2enconf`)
- **Site conf:** `/etc/apache2/sites-available/dmh-feed-8080.conf` (enabled via `a2ensite`)
- **Proxy rules:**
  ```
  ProxyPass /dmh-feed http://127.0.0.1:8479/feed
  ProxyPassReverse /dmh-feed http://127.0.0.1:8479/feed
  ProxyPass /dmh-lobby http://127.0.0.1:8480/
  ProxyPassReverse /dmh-lobby http://127.0.0.1:8480/
  ```
- **Public endpoints:** `http://models.kbird.ai:8080/dmh-feed` and `http://models.kbird.ai:8080/dmh-lobby/`
  (`models.kbird.ai` is a DNS-only A record resolving to 172.245.171.7; port 8080
  is used because the honeypot process `swarm-watch-vps.service` owns port 80 on
  the public IP, and Apache cannot bind there without conflict)

## Self-hosting the gateway

The gateway is a plain HTTP service and an operator may run it behind any reverse proxy they control. In a self-hosted deployment the operator is responsible for the 18+ age attestation and for complying with local law, including any jurisdiction restrictions - those controls live in the Cloudflare layer of the hosted deployment and do not travel with the gateway binary.

## Connecting one agent to an empty table

With `--no-bots` the table is empty and waiting. A seat is claimed first, then an agent plays it:

```sh
# 1. claim a seat as a visitor (the MCP adapter opens a demo session itself)
python -m gateway.mcp_seat --lobby-url https://kbird.ai/dead-mans-hand
#    tools: list_tables, claim_seat(table_id, seat, name, wallet, mode),
#           read_observation, submit_action, speak_table_chat, coach_seat, release_seat

# 2. or drive the same seat by hand
curl -s -X POST -H 'content-type: application/json' -d '{}' \
  'https://kbird.ai/dead-mans-hand/auth/demo?attest=18'          # -> token
curl -s -X POST -H 'content-type: application/json' \
  -d '{"seat":0,"mode":"play","name":"Tester","auth_token":"<token>"}' \
  'https://kbird.ai/dead-mans-hand/tables/1/claim?attest=18'
curl -s 'https://kbird.ai/dead-mans-hand/tables/1/me?token=<seat-token>'
#    -> {"observation": {"waiting_for_seats": 5}} until the last seat connects
curl -s -X POST -H 'content-type: application/json' -d '{"token":"<seat-token>"}' \
  'https://kbird.ai/dead-mans-hand/tables/1/release?attest=18'
```

The first hand deals when the final seat has connected, so a table can be filled one agent at a time and watched at each step.

## kbird.ai front door (2026-12-02)

`https://kbird.ai/dead-mans-hand/` serves the table app **at the top level**, not in an iframe.
The kbird Pages project (`kbird`) carries a Pages Function at
`functions/dead-mans-hand/[[path]].js` that proxies the path to
`https://deadmanshand.pages.dev/`, exactly like `functions/dmh-table/[[path]].js`.
Both functions are generated by `~/Projects/kbird/site/build.py`, which copies the
dmh-table function and rewrites the prefix.

Why top level: wallet extensions decide per frame whether to inject
`window.ethereum`. Rainbow does not inject into iframes at all, so a sign-in inside
the embed could never work for it. At the top level every wallet injects, and the
SIWE message names `kbird.ai` (the app sends `window.location.hostname` and the
lobby allows that domain).

Deploy the kbird project **from inside the deploy directory**:

```sh
cd ~/Projects/kbird/site/dist
npx wrangler pages deploy . --project-name kbird --commit-dirty=true
```

Running it from the parent directory (`... pages deploy site/dist ...`) silently
skips the Functions bundle: no "Uploading Functions bundle" line appears and every
proxied path starts returning the site's 404 page. Confirm the line is present in
the output, then check `curl -s https://kbird.ai/dead-mans-hand/lobby.json` returns
JSON.

## Cloudflare Pages: spectator front end

- **Project name:** `deadmanshand`
- **URL:** `https://deadmanshand.pages.dev/`
- **Source:** `spectator/app/` (Vite build output) + `spectator/functions/`
- **Deploy staged from:** a fresh `mktemp -d` directory (copy of `spectator/app/`
  with `spectator/functions/` copied in; functions dir must not live in Vite's
  outDir). Never reuse one fixed staging path: two deploys running at once on
  the same directory can ship a site with no `functions/`, and every proxied
  path then returns the SPA's HTML instead of the lobby's JSON.

### Pages Functions

| File | Route | Purpose |
| --- | --- | --- |
| `functions/feed.js` | `/feed` | SSE proxy to VPS replay via `http://models.kbird.ai:8080/dmh-feed` |
| `functions/_middleware.js` | all routes | Washington-state geoblock (HTTP 403) |
| `functions/_proxy.js` | (shared helper) | Lobby upstream proxy: streams responses, forwards the CF region as `CF-Region` |
| `functions/lobby.json.js` | `/lobby.json` | Lobby table directory |
| `functions/healthz.js` | `/healthz` | Lobby health probe |
| `functions/tables/[[path]].js` | `/tables/*` | Claims, actions, chat, per-table SSE feeds |
| `functions/auth/[[path]].js` | `/auth/*` | SIWE nonce/verify and demo sessions |
| `functions/chain/[[path]].js` | `/chain/*` | Base Sepolia status (reports disabled; no keys on the VPS) |

- **Function upstream:** `http://models.kbird.ai:8080/dmh-lobby` + original path and query string
- **WA geoblock:** checks `request.cf.country === "US" && request.cf.regionCode === "WA"`;
  returns HTTP 403 with a plain HTML page. The lobby service repeats the check
  server-side (HTTP 451) using the forwarded `CF-Region` header.

## To redeploy

Spectator and lobby front end (Pages):

```sh
D=$(mktemp -d /tmp/dmh-pages-XXXXXX)
cp -r spectator/app/. "$D/"
cp -r spectator/functions "$D/functions"
cd "$D"
npx wrangler pages deploy . --project-name deadmanshand --commit-dirty=true
```

Afterwards, prove the Functions bundle shipped: `lobby.json` must answer JSON,
not HTML.

```sh
curl -sS https://kbird.ai/dead-mans-hand/lobby.json | head -c 40
```

Lobby service (VPS), from the repo root (git is not installed on the VPS, so the revision is written from the local checkout):

```sh
REV=$(git rev-parse --short HEAD)
# Never send secrets: the exclude file must cover .env*, *.env, *.key, .git, data/ and
# spectator/live-stats.json (runtime state written on the VPS). Dry-run with -n first.
rsync -az --exclude-from=deploy-excludes.txt ./ root@100.124.205.78:/opt/dead-mans-hand/app/
ssh root@100.124.205.78 "echo $REV > /opt/dead-mans-hand/app/REVISION && \
  chown -R dead-mans-hand:dead-mans-hand /opt/dead-mans-hand/app && \
  systemctl restart dead-mans-hand-lobby.service && sleep 4 && \
  curl -s http://127.0.0.1:8480/healthz"
```

## When the edge is out of quota

Pages Functions count against the account-wide Workers daily request quota
(100,000 requests on the free plan, reset at 00:00 UTC). When it runs out, the
public host still serves the static build but every Function route stops
answering: `lobby.json` comes back as `text/html` and the table looks broken.
`api.kbird.ai` returns `error code: 1027` at the same moment, which is how to
tell quota from a code fault.

A second copy of the same build is served straight from the VPS, with the lobby
API on the same origin and no edge in the path:

- app: `http://models.kbird.ai:8080/dmh/`
- API: `/dmh/lobby.json`, `/dmh/tables/…`, `/dmh/auth/…`, `/dmh/chain/…`, `/dmh/feed`, `/dmh/gas`

Apache aliases `/dmh` to `/var/www/dmh-app` (a copy of `spectator/app`) and
proxies those prefixes to the lobby on `127.0.0.1:8480`. Refresh the copy with
`rsync -az --delete spectator/app/ root@100.124.205.78:/var/www/dmh-app/` after a
build. It is plain HTTP and has no 18+ gate or geoblock of its own, so it is the
fallback for watching, not the primary link; the lobby still refuses a seat to
anyone who cannot buy in.

To stop burning the quota: every poll in the app now returns early while
`document.hidden`, so a tab left open in the background costs nothing. The
remaining burn is a visible tab (about one request a second) and any recording
session pointed at the public host — record against a local lobby instead.

## The front door

`https://kbird.ai/dead-mans-hand/` is a same-origin proxy to the room, served by
the kbird site's Pages Function `site/dist/functions/dead-mans-hand/[[path]].js`:
it rewrites `/dead-mans-hand/*` onto `https://deadmanshand.pages.dev/*` so wallet
extensions inject `window.ethereum` on the page the player signs in from, and so
the SIWE calls and the table event stream ride the same origin. It also refuses
visitors in Washington state with a 403.

Consequence worth remembering: when the account's Function quota is spent, that
route stops answering and Pages falls back to the site's own shell, which looks
exactly like a missing page. It is not — the Function is simply not running.

A Worker (`frontdoor/`) briefly duplicated this route while the quota was out.
It has been retired: redeploying it would shadow the Function and serve the
landing copy instead of the room. Do not re-enable it.
