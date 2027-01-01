import PAGE from "./dashboard.html";
import VIEW_PAGE from "./viewer.html";
import { admin } from "./admin.js";
import { authenticate, isLocked } from "./auth.js";
import { enroll } from "./enroll.js";
import { licenceAnswer } from "./license.js";
import { json } from "./lib.js";
import { audit, blocks, devices, getFile, pull, push, putFile, row } from "./sync.js";
import { manageViewers, viewer } from "./viewer.js";
import { minimumVersion, olderThan, recoveryState, versionAnswer } from "./releases.js";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/health") return json(200, { ok: true });
    if (url.pathname === "/view" || url.pathname === "/view/") return new Response(VIEW_PAGE, { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "content-security-policy": "default-src 'none'; connect-src 'self'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'" } });
    if (url.pathname === "/admin" || url.pathname === "/admin/") return new Response(PAGE, { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
    if (url.pathname.startsWith("/admin/api/")) return admin(env, request, url);
    if (url.pathname.startsWith("/api/v1/view/")) return viewer(env, request, url);                      // can only read
    if (request.method === "POST" && url.pathname === "/api/v1/enroll") return enroll(env, request);   // needs a one-time code
    const bodyText = request.method === "GET" ? "" : await request.text();
    if (bodyText.length > 1_000_000) return json(413, { message: "That request is far too large." });
    if (bodyText && !/^\s*[\[{]/.test(bodyText)) return json(400, { message: "That request is not valid." });
    const auth = await authenticate(env, request, bodyText);
    if (auth.response) return auth.response;
    const dev = auth.device;
    if (["/api/v1/push", "/api/v1/blocks"].includes(url.pathname) && request.method === "POST") {          // a program version the owner has declared too old may not send changes
      const mine = (request.headers.get("User-Agent") || "").match(/LabuuhCargo\/([\d.]+)/);
      const minimum = await minimumVersion(env);
      if (mine && olderThan(mine[1], minimum)) return json(426, { message: `This program (${mine[1]}) is too old. Install version ${minimum} or newer. Your data is safe on this computer.`, upgrade_required: true, minimum });
    }
    if (request.method === "POST" && url.pathname === "/api/v1/push") return push(env, request, dev, bodyText);
    if (request.method === "GET" && url.pathname === "/api/v1/pull") return pull(env, url, dev);
    if (request.method === "GET" && url.pathname === "/api/v1/row") return row(env, url, dev);
    if (request.method === "POST" && url.pathname === "/api/v1/blocks") return blocks(env, dev, bodyText);
    if (request.method === "POST" && url.pathname === "/api/v1/files") return isLocked(dev) ? json(403, { locked: true, message: "This computer is locked." }) : putFile(env, dev, bodyText);
    if (request.method === "GET" && url.pathname === "/api/v1/files") return getFile(env, url, dev);
    if (request.method === "GET" && url.pathname === "/api/v1/devices") return devices(env, dev);
    if (request.method === "GET" && url.pathname === "/api/v1/audit") return audit(env, url, dev);
    if (request.method === "GET" && url.pathname === "/api/v1/version") return versionAnswer(env);
    if (request.method === "GET" && url.pathname === "/api/v1/recovery") return json(200, await recoveryState(env));
    if (url.pathname === "/api/v1/viewers" || url.pathname === "/api/v1/viewers/status") return manageViewers(env, request, url, dev, bodyText);
    if (request.method === "GET" && url.pathname === "/api/v1/license") return licenceAnswer(env, dev);
    return json(404, { message: "Not found" });
  },
};
