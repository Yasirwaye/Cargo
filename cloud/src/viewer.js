// The read-only phone viewer. Its routes can only read; every other method is refused here and there is no write code behind them.
import { b64u, enc, json, nairobiToday, nowIso, sha256hex } from "./lib.js";

export const viewerHash = (env, id, pin) => sha256hex(`${id}:${pin}:${env.VIEWER_SECRET}`);

async function hmacKey(env) {
  return crypto.subtle.importKey("raw", enc.encode(env.VIEWER_SECRET), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
}

async function makeToken(env, viewerId) {
  const body = b64u(enc.encode(JSON.stringify({ scope: "view", viewer: viewerId, exp: Date.now() / 1000 + 900 })));
  return `LBV1.${body}.${b64u(new Uint8Array(await crypto.subtle.sign("HMAC", await hmacKey(env), enc.encode(body))))}`;
}

async function readToken(env, request) {
  const [kind, body, signature] = (request.headers.get("Authorization") || "").replace("Bearer ", "").split(".");
  if (kind !== "LBV1" || !body || !signature) return null;
  const expected = b64u(new Uint8Array(await crypto.subtle.sign("HMAC", await hmacKey(env), enc.encode(body))));
  if (expected !== signature) return null;
  const data = JSON.parse(atob(body.replaceAll("-", "+").replaceAll("_", "/")));
  return data.scope === "view" && data.exp > Date.now() / 1000 ? data : null;
}

const startOfTodayUtc = () => new Date(`${nairobiToday()}T00:00:00+03:00`).toISOString();

export async function viewer(env, request, url) {
  if (request.method !== "GET" && url.pathname !== "/api/v1/view/login") return json(405, { message: "The phone viewer can only read." });
  if (url.pathname === "/api/v1/view/login") {
    const { viewer_id: id, pin } = await request.json();
    const row = await env.DB.prepare("SELECT * FROM viewers WHERE id = ?1 AND status = 'ACTIVE'").bind(id || "").first();
    if (!row) return json(401, { message: "Wrong viewer or PIN." });
    if (row.locked_until && row.locked_until > nowIso()) return json(429, { message: "Too many wrong tries. Try again in 15 minutes." });
    if (row.pin_hash !== (await viewerHash(env, row.id, pin))) {
      const fails = row.failed_attempts + 1;
      await env.DB.prepare("UPDATE viewers SET failed_attempts = ?2, locked_until = ?3 WHERE id = ?1").bind(row.id, fails, fails >= 5 ? new Date(Date.now() + 900000).toISOString().replace(/\.\d+Z$/, "Z") : null).run();
      return json(401, { message: "Wrong viewer or PIN." });
    }
    await env.DB.prepare("UPDATE viewers SET failed_attempts = 0, locked_until = NULL WHERE id = ?1").bind(row.id).run();
    return json(200, { token: await makeToken(env, row.id) });
  }
  const who = await readToken(env, request);
  const me = who && await env.DB.prepare("SELECT * FROM viewers WHERE id = ?1 AND status = 'ACTIVE'").bind(who.viewer).first();
  if (!me) return json(401, { message: "Sign in again." });                  // a viewer who is switched off is cut off at the next request
  const scope = [me.tenant_id, me.branch_id];
  if (url.pathname === "/api/v1/view/shipments") {
    const q = `%${(url.searchParams.get("q") || "").replace(/[%_]/g, "")}%`;
    const { results } = await env.DB.prepare(`SELECT s.id, s.ref, s.derived_status, s.currency, s.carrier, s.tracking_no, s.created_at, c.name AS customer
      FROM shipments s LEFT JOIN customers c ON c.id = s.customer_id WHERE s.tenant_id = ?1 AND s.branch_id = ?2 AND (s.ref LIKE ?3 OR c.name LIKE ?3 OR c.phone LIKE ?3 OR s.tracking_no LIKE ?3)
      ORDER BY s.created_at DESC LIMIT 25`).bind(...scope, q).all();
    return json(200, { shipments: results, as_of: nowIso() });
  }
  if (url.pathname === "/api/v1/view/shipment") {
    const id = url.searchParams.get("id") || "";
    const [shipment, packages, charges, payments, events] = await env.DB.batch([
      env.DB.prepare("SELECT s.*, c.name AS customer_name, c.phone AS customer_phone FROM shipments s LEFT JOIN customers c ON c.id = s.customer_id WHERE s.id = ?1 AND s.tenant_id = ?2 AND s.branch_id = ?3").bind(id, ...scope),
      env.DB.prepare("SELECT package_ref, weight_g, length_mm, width_mm, height_mm, description FROM shipment_packages WHERE shipment_id = ?1 AND tenant_id = ?2 ORDER BY package_no").bind(id, me.tenant_id),
      env.DB.prepare("SELECT kind, description, amount_minor, currency FROM shipment_charges WHERE shipment_id = ?1 AND tenant_id = ?2 ORDER BY created_at").bind(id, me.tenant_id),
      env.DB.prepare("SELECT entry_type, amount_minor, currency, method, created_at FROM payments WHERE shipment_id = ?1 AND tenant_id = ?2 ORDER BY created_at").bind(id, me.tenant_id),
      env.DB.prepare("SELECT type, validation_state, occurred_at FROM shipment_events WHERE shipment_id = ?1 AND tenant_id = ?2 ORDER BY occurred_at, created_at").bind(id, me.tenant_id)]);
    if (!shipment.results.length) return json(404, { message: "Not found" });
    const ship = shipment.results[0];
    const billed = charges.results.reduce((n, c) => n + c.amount_minor, 0);
    const paid = (await env.DB.prepare("SELECT COALESCE(SUM(CASE WHEN entry_type = 'payment' THEN COALESCE(amount_in_shipment_ccy_minor, amount_minor) ELSE -COALESCE(amount_in_shipment_ccy_minor, amount_minor) END), 0) - (SELECT COALESCE(SUM(applied_in_shipment_ccy_minor), 0) FROM cash_exchanges WHERE shipment_id = ?1 AND kind = 'change_given') AS paid FROM payments WHERE shipment_id = ?1").bind(id).first()).paid;
    return json(200, { shipment: { ref: ship.ref, status: ship.derived_status, currency: ship.currency, customer: ship.customer_name, phone: ship.customer_phone, carrier: ship.carrier, tracking_no: ship.tracking_no },
      packages: packages.results, charges: charges.results, payments: payments.results, events: events.results, totals: { currency: ship.currency, billed_minor: billed, paid_minor: paid, balance_minor: billed - paid } });
  }
  if (url.pathname === "/api/v1/view/today") {                                  // always grouped by currency, never added together
    const since = startOfTodayUtc();
    const [received, created, exchanges] = await env.DB.batch([
      env.DB.prepare("SELECT currency, method, SUM(CASE WHEN entry_type = 'payment' THEN amount_minor ELSE -amount_minor END) AS total_minor, count(*) AS entries FROM payments WHERE tenant_id = ?1 AND branch_id = ?2 AND created_at >= ?3 GROUP BY currency, method").bind(...scope, since),
      env.DB.prepare("SELECT count(*) AS n FROM shipments WHERE tenant_id = ?1 AND branch_id = ?2 AND created_at >= ?3").bind(...scope, since),
      env.DB.prepare("SELECT kind, from_currency, to_currency, SUM(from_amount_minor) AS from_minor, SUM(to_amount_minor) AS to_minor, count(*) AS entries FROM cash_exchanges WHERE tenant_id = ?1 AND branch_id = ?2 AND created_at >= ?3 GROUP BY kind, from_currency, to_currency").bind(...scope, since)]);
    return json(200, { date: nairobiToday(), payments_by_currency: received.results, shipments_created: created.results[0].n, cash_exchanges: exchanges.results });
  }
  if (url.pathname === "/api/v1/view/health") {
    const { results } = await env.DB.prepare("SELECT label, device_id, app_version, last_sync_at, status FROM devices WHERE tenant_id = ?1 AND branch_id = ?2").bind(...scope).all();
    return json(200, { devices: results, as_of: nowIso() });
  }
  return json(404, { message: "Not found" });
}
