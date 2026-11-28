# Deployment Notes: Phase 7

Recorded after the Phase 7 judge-path deployment on 2026-11-28.

---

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
- **Proxy rule:**
  ```
  ProxyPass /dmh-feed http://127.0.0.1:8479/feed
  ProxyPassReverse /dmh-feed http://127.0.0.1:8479/feed
  ```
- **Public endpoint:** `http://models.kbird.ai:8080/dmh-feed`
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
| `functions/feed.js` | `/feed` | SSE proxy to VPS via `http://models.kbird.ai:8080/dmh-feed` |
| `functions/_middleware.js` | all routes | Washington-state geoblock (HTTP 403) |

- **Function upstream:** `http://models.kbird.ai:8080/dmh-feed` + original query string
- **WA geoblock:** checks `request.cf.country === "US" && request.cf.regionCode === "WA"`;
  returns HTTP 403 with a plain HTML page

## To redeploy

```sh
rm -rf /tmp/dmh-pages-deploy
mkdir -p /tmp/dmh-pages-deploy
cp -r spectator/app/. /tmp/dmh-pages-deploy/
cp -r spectator/functions /tmp/dmh-pages-deploy/
cd /tmp/dmh-pages-deploy
npx wrangler pages deploy . --project-name deadmanshand --commit-dirty=true
```
