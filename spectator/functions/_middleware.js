/**
 * Pages Function middleware: Washington-state geoblock.
 *
 * Applied to all routes. If the request originates from Washington state (US),
 * returns HTTP 403 with a plain explanation. Otherwise passes through.
 *
 * Policy: docs/DECISIONS.md item 2.
 */
export async function onRequest(context) {
  const cf = context.request.cf;
  if (cf && cf.country === "US" && cf.regionCode === "WA") {
    return new Response(
      `<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Not Available</title></head>
<body>
<h1>Not Available in Washington State</h1>
<p>This demonstration is not available in Washington state.</p>
<p>Dead Man's Hand is a play-money simulation for AI agents.
Chips are testnet tokens with no cash value and cannot be cashed out.</p>
</body>
</html>`,
      {
        status: 403,
        headers: { "Content-Type": "text/html; charset=utf-8" },
      }
    );
  }
  return context.next();
}
