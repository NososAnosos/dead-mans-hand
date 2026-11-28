/**
 * Pages Function: GET /feed
 *
 * Proxies the SSE replay feed from the VPS spectator service via
 * http://models.kbird.ai:8080/dmh-feed. Using a hostname avoids
 * Cloudflare Workers error 1003 (raw-IP fetches are blocked), and
 * port 8080 is in the Workers-allowed port list.
 */
export async function onRequest(context) {
  const { request } = context;

  // Only handle GET; let other methods fall through (middleware handles geoblock)
  if (request.method !== "GET") {
    return new Response("Method Not Allowed", { status: 405 });
  }

  const url = new URL(request.url);
  const upstream = "http://models.kbird.ai:8080/dmh-feed" + url.search;

  let upstreamResponse;
  try {
    upstreamResponse = await fetch(upstream, {
      headers: { Accept: "text/event-stream" },
    });
  } catch (err) {
    return new Response("upstream fetch failed: " + String(err), { status: 502 });
  }

  if (!upstreamResponse.ok) {
    return new Response(await upstreamResponse.text(), {
      status: upstreamResponse.status,
    });
  }

  return new Response(upstreamResponse.body, {
    status: 200,
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-store",
      "X-Accel-Buffering": "no",
    },
  });
}
