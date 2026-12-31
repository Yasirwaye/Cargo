import { authenticate } from "./auth.js";
import { enroll } from "./enroll.js";
import { licenceAnswer } from "./license.js";
import { json } from "./lib.js";
import { blocks, pull, push } from "./sync.js";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/health") return json(200, { ok: true });
    if (request.method === "POST" && url.pathname === "/api/v1/enroll") return enroll(env, request);   // the only unsigned route: it needs a one-time code
    const bodyText = request.method === "GET" ? "" : await request.text();
    const auth = await authenticate(env, request, bodyText);
    if (auth.response) return auth.response;
    const dev = auth.device;
    if (request.method === "POST" && url.pathname === "/api/v1/push") return push(env, request, dev, bodyText);
    if (request.method === "GET" && url.pathname === "/api/v1/pull") return pull(env, url, dev);
    if (request.method === "POST" && url.pathname === "/api/v1/blocks") return blocks(env, dev, bodyText);
    if (request.method === "GET" && url.pathname === "/api/v1/license") return licenceAnswer(env, dev);
    return json(404, { message: "Not found" });
  },
};
