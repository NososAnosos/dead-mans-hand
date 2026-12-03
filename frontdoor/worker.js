/**
 * The front door at kbird.ai/dead-mans-hand/.
 *
 * The landing page lives outside the kbird site build (it was written for the
 * Kiroween submission), so a route is a smaller change than redeploying the
 * whole site to carry one file. Everything else on kbird.ai is untouched:
 * styles, tracks and images are fetched from the site root by the page itself.
 */
import page from "./landing.html";

export default {
  async fetch(request) {
    const url = new URL(request.url);
    if (url.pathname !== "/dead-mans-hand" && url.pathname !== "/dead-mans-hand/") {
      return Response.redirect("https://kbird.ai/dead-mans-hand/", 302);
    }
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("method not allowed", { status: 405, headers: { allow: "GET, HEAD" } });
    }
    return new Response(request.method === "HEAD" ? null : page, {
      headers: {
        "content-type": "text/html; charset=utf-8",
        "cache-control": "public, max-age=60",
      },
    });
  },
};
