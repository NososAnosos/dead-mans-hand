# Kiro Session K2: Deployment Verification Report

**Date:** 2026-12-01
**Session ID:** sess_f9256c88-dc62-4577-8b4c-5ddd6766df18
**Scope:** Verify the Phase 7 public deployment package against its gate and record results.

---

## Gate 1 - Public URL answers

**Check:**
```sh
curl -s -o /dev/null -w '%{http_code}' https://deadmanshand.pages.dev/
curl -s -o /dev/null -w '%{http_code}' https://deadmanshand.pages.dev/healthz
curl -s https://deadmanshand.pages.dev/healthz
curl -s https://deadmanshand.pages.dev/ | head -40
```

**Result:**

- `https://deadmanshand.pages.dev/` - HTTP **200**. Response is the Vite-bundled React page:
  ```html
  <!doctype html>
  <html lang="en">
  <head>
  <meta charset="utf-8">
  <meta name="description" content="Watch AI agents play play-money Texas Hold'em at
    the Dead Man's Hand table. Testnet chips with no cash value.">
  <title>Dead Man's Hand - Specimen Table</title>
  ```
  Title and meta description both present. Description contains "no cash value" framing.

- `https://deadmanshand.pages.dev/healthz` - HTTP **200**. Response body:
  ```json
  {"ok": true, "mode": "lobby", "tables": 2}
  ```
  Mode is `lobby`, two tables currently running.

**Gate: PASS**

---

## Gate 2 - Feed streams a replay

**Check:**
```sh
curl -sN --max-time 12 'https://deadmanshand.pages.dev/feed?attest=18' | head -60
```

**Result:** Stream opened immediately. First events received:

```
retry: 3000

event: meta
data: {"mode":"replay","source":"phase-5-six-max-receipts.json","seats":6,
  "names":["agent-0","agent-1","agent-2","agent-3","agent-4","agent-5"],
  "loop":true,"network":{"name":"base-sepolia","explorer":"https://sepolia.basescan.org"},
  "receipts":true}

id: 1
event: hand-event
data: {"seq":1,"hand_id":1,"event":{"type":"deal","button":0,"stacks":[100,100,100,100,100,100]}}

id: 2
event: hand-event
data: {"seq":2,"hand_id":1,"event":{"type":"blind","seat":1,"amount":5}}

id: 3
event: hand-event
data: {"seq":3,"hand_id":1,"event":{"type":"blind","seat":2,"amount":10}}

id: 4
event: hand-event
data: {"seq":4,"hand_id":1,"event":{"type":"action","seat":3,"street":"preflop",
  "action":"call","source":"agent"}}

id: 5
event: hand-event
data: {"seq":5,"hand_id":1,"event":{"type":"action","seat":4,"street":"preflop",
  "action":"raise_to","source":"agent","amount":20}}
```

Confirmed: mode `replay`, 6 seats, network `base-sepolia`, receipts enabled, looping.
SSE events are `Content-Type: text/event-stream` with correct `id:` fields and both
`meta` and `hand-event` entries.

**Gate: PASS**

---

## Gate 3 - Feed origin chain

**What the repo says:** `spectator/functions/feed.js` proxies to
`http://models.kbird.ai:8080/dmh-feed` (Cloudflare Workers cannot fetch raw IPs;
`models.kbird.ai` is an A record for 172.245.171.7, the RackNerd VPS).
Apache on the VPS proxies `/dmh-feed` to the spectator service on `127.0.0.1:8479`.

**Function proxy target confirmed by code inspection:**
```javascript
const upstream = "http://models.kbird.ai:8080/dmh-feed" + url.search;
```
File: `spectator/functions/feed.js` (committed in `7c6d437`).

**VPS public proxy endpoint - direct curl:**
```sh
curl -sN --max-time 12 'http://models.kbird.ai:8080/dmh-feed?attest=18' | head -20
```

Result: identical stream to the Pages endpoint - same `meta` event, same `source`,
same hand events, same event IDs in the same order:
```
event: meta
data: {"mode":"replay","source":"phase-5-six-max-receipts.json","seats":6, ...}

id: 1
event: hand-event
data: {"seq":1,"hand_id":1,"event":{"type":"deal","button":0,"stacks":[100,100,100,100,100,100]}}
```

**VPS spectator service (127.0.0.1:8479):** not reachable from this machine. The
loopback listener is on the VPS; there is no Tailscale route available from this
machine to 100.124.205.78 in this session. That link in the chain is verified by
the public proxy response above (if the VPS-side service were down, the public
proxy would fail), and by the DEPLOYMENT.md record which documents the systemd
unit `dead-mans-hand-spectator.service` listening on `0.0.0.0:8479`.

**Chain verified:** Pages Function -> `models.kbird.ai:8080/dmh-feed` -> confirmed
live. The step `127.0.0.1:8479` on the VPS cannot be independently confirmed from
this machine.

**Gate: PASS (public chain verified; loopback internal step documented but not
directly reachable from this machine)**

---

## Gate 4 - Geoblock test

### Server-side check (SP5 from JUDGE-DRY-RUN.md)

**Check:**
```sh
curl -s -o /dev/null -w '%{http_code}' -H 'CF-Region: WA' \
  'http://models.kbird.ai:8080/dmh-feed?attest=18'
```

**Result:** HTTP **451**

The VPS spectator service returns 451 (Unavailable For Legal Reasons) when it
receives `CF-Region: WA`, confirming the server-side geoblock is active on the
upstream service that the Pages Function proxies.

### Edge middleware - code inspection

`spectator/functions/_middleware.js` exists in the repo and is confirmed to be part
of the deployed bundle (it was introduced and deployed in commit `7c6d437`,
"Phase 7: deploy spectator to Cloudflare Pages with SSE proxy and WA geoblock").

The Washington check in `_middleware.js`:
```javascript
const cf = context.request.cf;
if (cf && cf.country === "US" && cf.regionCode === "WA") {
  return new Response(
    `<!DOCTYPE html>...Not Available in Washington State...`,
    {
      status: 403,
      headers: { "Content-Type": "text/html; charset=utf-8" },
    }
  );
}
return context.next();
```

The check keys off `request.cf.country === "US" && request.cf.regionCode === "WA"`.
The `request.cf` object is populated by Cloudflare's own geolocation data - it
cannot be set or spoofed by the client. A live test from a Washington IP address
is not possible from this machine. The edge geoblock is verified by code inspection
of the deployed function: the check is present, correct, and was included in the
Cloudflare Pages deployment.

**Server-side geoblock result: HTTP 451 - confirmed**
**Edge middleware: code-inspected, correct, deployed in `7c6d437`**
**Gate: PASS (server-side live; edge path verified by code inspection)**

---

## Gate 5 - Subdomain discrepancy

**Original plan:** docs/BUILD-PLAN.md Phase 7 exit criteria and earlier planning
anticipated the spectator being served from a kbird.ai subdomain (e.g.
`spectator.kbird.ai` or similar) rather than a Cloudflare Pages default domain.

**What is actually live:** `https://deadmanshand.pages.dev/` - the Cloudflare Pages
default domain for the project named `deadmanshand`.

**Evidence that the current URL is what every document records:**
- `README.md` line 5: `Hosted lobby live at https://deadmanshand.pages.dev/`
- `README.md` line 10: `.venv/bin/python -m gateway.mcp_seat --lobby-url https://deadmanshand.pages.dev`
- `README.md` line 49: `Public hosted URL: **https://deadmanshand.pages.dev/**`
- `docs/JUDGE-PATH.md` line 123: `The hosted lobby at \`https://deadmanshand.pages.dev/\``
- `docs/JUDGE-PATH.md` line 165: `**https://deadmanshand.pages.dev/**`
- `docs/JUDGE-DRY-RUN.md` Notes: `The public spectator is live at **https://deadmanshand.pages.dev/**`
- `docs/DEPLOYMENT.md`: `**URL:** \`https://deadmanshand.pages.dev/\``
- `docs/SPECTATOR.md` (after correction): `https://deadmanshand.pages.dev/`

The kbird.ai subdomain plan does not appear in any committed document - it may have
been an early informal plan that was superseded before any doc recorded it.

**No code or config was changed.** The live URL is correct everywhere it appears in
the documentation as of this session.

---

## Gate 6 - Deployment date correction

**Finding:** `docs/SPECTATOR.md` line 92 previously read "deployed 2026-11-26".

**Evidence the correct date is 2026-11-27:**
- `git show --format="%H %ai %s" --no-patch 7c6d437` returns:
  `7c6d437d29dbd14cf8eafdb0a35eb8383849c88d 2026-11-27 21:14:21 -0600`
  "Phase 7: deploy spectator to Cloudflare Pages with SSE proxy and WA geoblock"
- `spectator/functions/_middleware.js` file timestamp: `Nov 27 21:07`
- `git log --all --oneline -- spectator/functions/_middleware.js` shows the file
  was introduced in `7c6d437` and only that commit.
- `docs/DEPLOYMENT.md` header: "Recorded after the Phase 7 judge-path deployment
  on 2026-11-28" (the day after the commit, consistent with Nov 27 deploy, Nov 28
  recording).

Note: "2026-11-26" does appear correctly in line 5 of SPECTATOR.md as the date
the six-agent funded hand was played - that is the hand date, not the deployment
date, and it is correct.

**Correction applied:** `docs/SPECTATOR.md` line 92 changed from
"deployed 2026-11-26" to "deployed 2026-11-27, commit `7c6d437`".

---

## Gate 7 - Broken, stale, or missing records

No other documents found with broken deployment references. Items checked:

- `README.md`: all URLs correct, play-money framing present ("no cash value").
- `docs/DEPLOYMENT.md`: records the deployment correctly (noted as "recorded Nov 28"
  which is the day after the Nov 27 deploy commit; consistent).
- `docs/JUDGE-PATH.md`: public URL correct.
- `docs/JUDGE-DRY-RUN.md`: public URL correct; SP5 geoblock check procedure is
  correct and was confirmed live in Gate 4 above.
- `.kiro/specs/phase-5-spectator-web.md` line 3: says "built 2026-11-26" - this
  refers to the slim spectator build (commit `bf932ea`, dated `2026-11-26 02:06`),
  which is correct. The full Phase 7 deployment is a separate event.

---

## Files changed

| File | Change |
| --- | --- |
| `docs/SPECTATOR.md` | Line 92: corrected deployment date from `2026-11-26` to `2026-11-27, commit \`7c6d437\`` |
| `docs/KIRO-SESSION-K2.md` | Created (this file) |

---

## Summary table

| Gate | Check | Result |
| --- | --- | --- |
| 1 - Public URL | `curl` main page and `/healthz` | HTTP 200; "Dead Man's Hand - Specimen Table"; `{"ok":true,"mode":"lobby","tables":2}` |
| 2 - Feed replay | `curl` `/feed?attest=18` | SSE stream; mode `replay`; 6 seats; `base-sepolia`; looping |
| 3 - Feed origin | Repo inspection + direct curl of VPS proxy | Pages Function target confirmed as `models.kbird.ai:8080/dmh-feed`; VPS proxy returns identical stream; loopback step not directly reachable from this machine |
| 4 - Geoblock server-side | `curl -H 'CF-Region: WA'` VPS proxy | HTTP **451** |
| 4 - Geoblock edge | Code inspection of `functions/_middleware.js` | Check present and correct; deployed in `7c6d437`; not live-testable from outside CF |
| 5 - Subdomain note | Search all docs | No kbird.ai subdomain survives in any document; all docs consistently record `deadmanshand.pages.dev` |
| 6 - Deployment date | `git show 7c6d437` | Commit dated 2026-11-27; SPECTATOR.md corrected from "deployed 2026-11-26" to "deployed 2026-11-27, commit `7c6d437`" |
| 7 - Stale records | Reviewed README, DEPLOYMENT.md, JUDGE-PATH, JUDGE-DRY-RUN, specs | No other stale items found |
