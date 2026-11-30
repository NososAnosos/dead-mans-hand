/**
 * Shared proxy helper for the hosted lobby Pages Functions.
 *
 * Forwards lobby API routes to the VPS lobby service via
 * http://models.kbird.ai:8080/dmh-lobby (Apache proxy to the lobby
 * systemd unit on 127.0.0.1:8480). Using a hostname avoids Cloudflare
 * Workers error 1003 (raw-IP fetches are blocked), and port 8080 is in
 * the Workers-allowed port list. Response bodies stream through, so the
 * per-table SSE feeds work the same way as the replay feed.
 *
 * The visitor's Cloudflare region is forwarded as CF-Region so the
 * lobby's own Washington-state gate (HTTP 451) sees the same signal as
 * the edge middleware (HTTP 403).
 */
const UPSTREAM = "http://models.kbird.ai:8080/dmh-lobby";

export async function proxyLobby(context) {
  const { request } = context;
  const url = new URL(request.url);
  const upstream = UPSTREAM + url.pathname + url.search;

  const headers = { Accept: request.headers.get("Accept") || "*/*" };
  const region = request.cf && request.cf.regionCode;
  if (region) headers["CF-Region"] = region;
  const contentType = request.headers.get("Content-Type");
  if (contentType) headers["Content-Type"] = contentType;

  const init = { method: request.method, headers };
  if (request.method !== "GET" && request.method !== "HEAD") {
    init.body = request.body;
  }

  let upstreamResponse;
  try {
    upstreamResponse = await fetch(upstream, init);
  } catch (err) {
    return new Response("upstream fetch failed: " + String(err), { status: 502 });
  }

  const responseHeaders = new Headers();
  const upstreamType = upstreamResponse.headers.get("Content-Type");
  if (upstreamType) responseHeaders.set("Content-Type", upstreamType);
  responseHeaders.set("Cache-Control", "no-store");
  if (upstreamType && upstreamType.includes("text/event-stream")) {
    responseHeaders.set("X-Accel-Buffering", "no");
  }
  return new Response(upstreamResponse.body, {
    status: upstreamResponse.status,
    headers: responseHeaders,
  });
}
