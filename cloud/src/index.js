import PAGE from "./dashboard.html";
import { admin } from "./admin.js";
import { authenticate } from "./auth.js";
import { enroll } from "./enroll.js";
import { licenceAnswer } from "./license.js";
import { json } from "./lib.js";
import { audit, blocks, devices, pull, push, row } from "./sync.js";
import { viewer } from "./viewer.js";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/health") return json(200, { ok: true });
    if (url.pathname === "/admin" || url.pathname === "/admin/") return new Response(PAGE, { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
    if (url.pathname.startsWith("/admin/api/")) return admin(env, request, url);
    if (url.pathname.startsWith("/api/v1/view/")) return viewer(env, request, url);                      // can only read
    if (request.method === "POST" && url.pathname === "/api/v1/enroll") return enroll(env, request);   // needs a one-time code
    const bodyText = request.method === "GET" ? "" : await request.text();
    const auth = await authenticate(env, request, bodyText);
    if (auth.response) return auth.response;
    const dev = auth.device;
    if (request.method === "POST" && url.pathname === "/api/v1/push") return push(env, request, dev, bodyText);
    if (request.method === "GET" && url.pathname === "/api/v1/pull") return pull(env, url, dev);
    if (request.method === "GET" && url.pathname === "/api/v1/row") return row(env, url, dev);
    if (request.method === "POST" && url.pathname === "/api/v1/blocks") return blocks(env, dev, bodyText);
    if (request.method === "GET" && url.pathname === "/api/v1/devices") return devices(env, dev);
    if (request.method === "GET" && url.pathname === "/api/v1/audit") return audit(env, url, dev);
    if (request.method === "GET" && url.pathname === "/api/v1/version") return json(200, { latest: env.LATEST_VERSION || "0.1.0", minimum: env.MIN_VERSION || "0.1.0" });
    if (request.method === "GET" && url.pathname === "/api/v1/license") return licenceAnswer(env, dev);
    return json(404, { message: "Not found" });
  },
};
