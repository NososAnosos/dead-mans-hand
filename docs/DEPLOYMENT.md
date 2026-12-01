# Deployment Notes: Phase 7

Recorded after the Phase 7 judge-path deployment on 2026-11-28. Lobby sections added 2026-11-30 (revision `65f6b60`).

---

## VPS: Lobby service (hosted lobby)

- **Systemd unit:** `dead-mans-hand-lobby.service`
- **Listening:** `127.0.0.1:8480` (loopback only; public traffic arrives via Apache and the Pages Functions)
- **Code:** `/opt/dead-mans-hand/app` (rsync of the repo; `REVISION` file records the deployed commit)
- **State:** `/opt/dead-mans-hand/lobby-state` (seat files, lobby audit record, strategies directory)
- **Exec:** `python -m gateway.lobby --host 127.0.0.1 --port 8480 --state-dir /opt/dead-mans-hand/lobby-state --seats 6 --hands 200 --seconds 20.0 --claim-ttl 900 --tournament`
- **Claim TTL:** a claim counts as active on any authenticated use (observation, action, chat, coaching). Claims idle past `--claim-ttl` (900 s = 15 min) are released by the table poll loop with a `claim-expired` audit event, so a crashed player cannot lock a seat until restart.
- **Tournament:** `--tournament` plays on to a single survivor. Without it a table is `done` as soon as any stack hits zero and stays finished — that is why hosted tables used to stop at the first all-in.
- **Demo sessions:** `/opt/dead-mans-hand/app/.env` (mode 0600) holds `DMH_DEMO_ADDRESS`, a throwaway address with no funds and no key on the host. Demo-session seats are bound to this address.
- **Chain bridge:** disabled by design. The VPS holds no house or judge keys, so `/chain/*` reports `{enabled: false}` and visitor play uses practice stacks. Enabling the bridge means placing testnet keys on the VPS; that is a separate decision for Kristopher.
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

## Cloudflare Pages: spectator front end

- **Project name:** `deadmanshand`
- **URL:** `https://deadmanshand.pages.dev/`
- **Source:** `spectator/app/` (Vite build output) + `spectator/functions/`
- **Deploy staged from:** `/tmp/dmh-pages-deploy` (copy of `spectator/app/` with
  `spectator/functions/` copied in; functions dir must not live in Vite's outDir)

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
rm -rf /tmp/dmh-pages-deploy
mkdir -p /tmp/dmh-pages-deploy
cp -r spectator/app/. /tmp/dmh-pages-deploy/
cp -r spectator/functions /tmp/dmh-pages-deploy/
cd /tmp/dmh-pages-deploy
npx wrangler pages deploy . --project-name deadmanshand --commit-dirty=true
```

Lobby service (VPS), from the repo root (git is not installed on the VPS, so the revision is written from the local checkout):

```sh
REV=$(git rev-parse --short HEAD)
rsync -az --exclude='.venv' --exclude='node_modules' --exclude='.wrangler' \
  --exclude='__pycache__' --exclude='*.pyc' --exclude='.pytest_cache' \
  ./ root@100.124.205.78:/opt/dead-mans-hand/app/
ssh root@100.124.205.78 "echo $REV > /opt/dead-mans-hand/app/REVISION && \
  chown -R dead-mans-hand:dead-mans-hand /opt/dead-mans-hand/app && \
  systemctl restart dead-mans-hand-lobby.service && sleep 4 && \
  curl -s http://127.0.0.1:8480/healthz"
```
