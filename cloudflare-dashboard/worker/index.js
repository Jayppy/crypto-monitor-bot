export default {
  async fetch(request, env) {
    const incoming = new URL(request.url);

    // The dashboard and API share one public origin (this Worker).
    // Only the three required API routes are forwarded to the private bot host.
    const allowed = new Set(["/api/health", "/api/status", "/api/control"]);
    if (incoming.pathname.startsWith("/api/")) {
      if (!allowed.has(incoming.pathname)) {
        return new Response("Not found", { status: 404 });
      }
      const expectedMethod = incoming.pathname === "/api/control" ? "POST" : "GET";
      if (request.method !== expectedMethod) {
        return new Response("Method not allowed", {
          status: 405,
          headers: { "Allow": expectedMethod, "Cache-Control": "no-store" }
        });
      }

      if (!env.BOT_API_ORIGIN || !env.DASHBOARD_API_TOKEN) {
        return new Response("Dashboard API is not configured.", { status: 503 });
      }

      let origin;
      try {
        origin = new URL(env.BOT_API_ORIGIN);
      } catch {
        return new Response("Invalid BOT_API_ORIGIN configuration.", { status: 500 });
      }
      if (origin.protocol !== "https:" || origin.username || origin.password) {
        return new Response("BOT_API_ORIGIN must be an HTTPS origin without credentials.", { status: 500 });
      }

      const target = new URL(incoming.pathname + incoming.search, origin);
      const headers = new Headers(request.headers);

      // Never trust a token supplied by the browser. Replace it with the
      // secret stored in this Worker, known only to the FadeHost API.
      headers.delete("x-dashboard-api-token");
      headers.delete("cookie");
      headers.delete("authorization");
      headers.delete("host");
      headers.set("X-Dashboard-API-Token", env.DASHBOARD_API_TOKEN);
      headers.set("Cache-Control", "no-store");

      const init = {
        method: request.method,
        headers,
        redirect: "manual"
      };
      if (request.method !== "GET" && request.method !== "HEAD") {
        init.body = request.body;
      }

      try {
        const upstream = await fetch(new Request(target.toString(), init));
        const responseHeaders = new Headers(upstream.headers);
        responseHeaders.set("Cache-Control", "no-store");
        responseHeaders.delete("set-cookie");
        responseHeaders.delete("server");
        return new Response(upstream.body, {
          status: upstream.status,
          statusText: upstream.statusText,
          headers: responseHeaders
        });
      } catch {
        return new Response("The NORTHSTAR bot API is unreachable.", { status: 502 });
      }
    }

    const asset = await env.ASSETS.fetch(request);
    const headers = new Headers(asset.headers);
    headers.set("Cache-Control", "no-store");
    headers.set("X-Content-Type-Options", "nosniff");
    headers.set("X-Frame-Options", "DENY");
    headers.set("Referrer-Policy", "no-referrer");
    headers.set("Content-Security-Policy", "default-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'");
    return new Response(asset.body, {
      status: asset.status,
      statusText: asset.statusText,
      headers
    });
  }
};
