// The read-only phone viewer. Its routes can only read; every other method is refused here and there is no write code behind them.
import { isLocked } from "./auth.js";
import { b64u, enc, json, nairobiToday, nowIso, sha256hex, toB64 } from "./lib.js";

const toHex = (bytes) => [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");

export const viewerHash = (env, id, pin) => sha256hex(`${id}:${pin}:${env.VIEWER_SECRET}`);

async function hmacKey(env) {
  return crypto.subtle.importKey("raw", enc.encode(env.VIEWER_SECRET), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
}

async function makeToken(env, viewerId) {
  const body = b64u(enc.encode(JSON.stringify({ scope: "view", viewer: viewerId, exp: Date.now() / 1000 + 900 })));   // 15 minutes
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

// What the company's licence means for the phone: a locked branch is shown with a banner (level A, read only) or not shown at all (level B, export only).
export function licenceOf(tenant, devices) {
  const features = (() => { try { return JSON.parse(tenant?.features || "{}"); } catch (e) { return {}; } })();
  if (!tenant || tenant.status === "cancelled") return { locked: true, level: "B", message: "This company's account is closed.", features };
  if (tenant.status === "suspended") return { locked: true, level: "A", message: "This company's account is suspended: you can look but nothing new arrives.", features };
  const live = devices.filter((d) => d.status === "ACTIVE" && d.expires_at);
  const locked = live.filter((d) => isLocked(d));
  const paidUntil = live.map((d) => d.expires_at).sort().pop() || null;
  if (live.length && locked.length === live.length) {
    const level = locked.some((d) => d.lock_level === "B") ? "B" : "A";
    return { locked: true, level, message: level === "B" ? "This branch is locked for non-payment. Ask the manager." : "This branch is locked for non-payment: you can look, but nothing new is being recorded.", features, paid_until: paidUntil };
  }
  return { locked: false, level: null, message: "", features, paid_until: paidUntil };
}

const BALANCE = `(COALESCE((SELECT SUM(amount_minor) FROM shipment_charges WHERE shipment_id = s.id), 0)
  - COALESCE((SELECT SUM(CASE WHEN entry_type = 'payment' THEN COALESCE(amount_in_shipment_ccy_minor, amount_minor) ELSE -COALESCE(amount_in_shipment_ccy_minor, amount_minor) END) FROM payments WHERE shipment_id = s.id), 0)
  + COALESCE((SELECT SUM(applied_in_shipment_ccy_minor) FROM cash_exchanges WHERE shipment_id = s.id AND kind = 'change_given'), 0))`;

export async function viewer(env, request, url) {
  if (request.method !== "GET" && !["/api/v1/view/login", "/api/v1/view/salt"].includes(url.pathname)) return json(405, { message: "The phone viewer can only read." });
  if (url.pathname === "/api/v1/view/salt") {                       // step one of signing in with an email: the salt, so the phone can hash the password itself (the password never travels)
    let parsed;
    try { parsed = await request.json(); } catch (error) { return json(400, { message: "That request is not valid." }); }
    const email = String(parsed?.email ?? "").trim().toLowerCase();
    const user = await env.DB.prepare("SELECT pin_hash FROM users WHERE lower(email) = ?1 AND status = 'active' AND pin_hash <> ''").bind(email).first();
    const fake = toHex(new Uint8Array(await crypto.subtle.sign("HMAC", await hmacKey(env), enc.encode("salt:" + email)))).slice(0, 32);    // an unknown email gets a steady made-up salt, so nobody can list who has an account
    return json(200, { salt: user ? user.pin_hash.split("$")[0] : fake, iterations: 200000 });
  }
  if (url.pathname === "/api/v1/view/login") {
    let parsed;
    try { parsed = await request.json(); } catch (error) { return json(400, { message: "That request is not valid." }); }
    if (parsed?.email) {                                             // staff: the same email and password as the program
      const email = String(parsed.email).trim().toLowerCase();
      const user = await env.DB.prepare("SELECT * FROM users WHERE lower(email) = ?1 AND status = 'active' AND approval = 'approved' AND pin_hash <> ''").bind(email).first();
      const wrong = json(401, { message: "The email or the password is not right." });
      if (!user) return wrong;
      const state = (await env.DB.prepare("SELECT * FROM phone_logins WHERE user_id = ?1").bind(user.id).first()) || { failed_attempts: 0, locked_until: null };
      if (state.locked_until && state.locked_until > nowIso()) return json(429, { message: "Too many wrong tries. Try again in 15 minutes." });
      const expected = user.pin_hash.split("$")[1] || "";
      const proof = String(parsed.proof ?? "");
      let diff = expected.length ^ proof.length;
      for (let i = 0; i < expected.length; i++) diff |= expected.charCodeAt(i) ^ (proof.charCodeAt(i) || 0);
      if (diff !== 0) {
        const fails = state.failed_attempts + 1;
        await env.DB.prepare("INSERT INTO phone_logins (user_id, failed_attempts, locked_until) VALUES (?1,?2,?3) ON CONFLICT(user_id) DO UPDATE SET failed_attempts = ?2, locked_until = ?3")
          .bind(user.id, fails, fails >= 5 ? new Date(Date.now() + 900000).toISOString().replace(/\.\d+Z$/, "Z") : null).run();
        return wrong;
      }
      await env.DB.prepare("DELETE FROM phone_logins WHERE user_id = ?1").bind(user.id).run();
      return json(200, { token: await makeToken(env, "u:" + user.id), name: user.name });
    }
    const { viewer_id: id, pin } = parsed || {};
    const row = await env.DB.prepare("SELECT * FROM viewers WHERE id = ?1 AND status = 'ACTIVE'").bind(id || "").first();
    if (!row) return json(401, { message: "Wrong viewer or PIN." });
    if (row.locked_until && row.locked_until > nowIso()) return json(429, { message: "Too many wrong tries. Try again in 15 minutes." });
    if (row.pin_hash !== (await viewerHash(env, row.id, pin))) {
      const fails = row.failed_attempts + 1;
      await env.DB.prepare("UPDATE viewers SET failed_attempts = ?2, locked_until = ?3 WHERE id = ?1").bind(row.id, fails, fails >= 5 ? new Date(Date.now() + 900000).toISOString().replace(/\.\d+Z$/, "Z") : null).run();
      return json(401, { message: "Wrong viewer or PIN." });
    }
    await env.DB.prepare("UPDATE viewers SET failed_attempts = 0, locked_until = NULL WHERE id = ?1").bind(row.id).run();
    return json(200, { token: await makeToken(env, row.id), name: row.name });
  }
  const who = await readToken(env, request);
  if (!who) return json(401, { message: "Sign in again." });
  const isStaff = String(who.viewer).startsWith("u:");                      // a staff member signed in with email and password, or an old-style phone viewer
  const me = isStaff
    ? await env.DB.prepare("SELECT id, tenant_id, branch_id, name FROM users WHERE id = ?1 AND status = 'active' AND approval = 'approved'").bind(who.viewer.slice(2)).first()
    : await env.DB.prepare("SELECT * FROM viewers WHERE id = ?1 AND status = 'ACTIVE'").bind(who.viewer).first();
  if (!me) return json(401, { message: "Sign in again." });                 // someone switched off is cut off at the next request
  const [tenantRows, deviceRows] = await env.DB.batch([
    env.DB.prepare("SELECT * FROM tenants WHERE id = ?1").bind(me.tenant_id),
    env.DB.prepare("SELECT d.device_id, d.status, d.label, d.app_version, d.last_sync_at, l.status AS lic_status, l.expires_at, l.grace_days, l.lock_level FROM devices d LEFT JOIN licenses l ON l.device_id = d.device_id WHERE d.tenant_id = ?1 AND d.branch_id = ?2").bind(me.tenant_id, me.branch_id)]);
  const licence = licenceOf(tenantRows.results[0], deviceRows.results);
  if (licence.features.viewer === false) return json(403, { message: "The phone viewer is switched off for this company.", switched_off: true });
  if (licence.locked && licence.level === "B") return json(403, { locked: true, message: licence.message });
  const reply = (body) => json(200, { ...body, licence: { locked: licence.locked, level: licence.level, message: licence.message, paid_until: licence.paid_until }, as_of: nowIso() });
  const scope = [me.tenant_id, me.branch_id];

  if (url.pathname === "/api/v1/view/refresh") return json(200, { token: await makeToken(env, who.viewer), name: me.name });       // keeps an open page signed in while it is being used
  if (url.pathname === "/api/v1/view/overview") {                             // the front page: status counts, what is owed per currency, today
    const since = startOfTodayUtc();
    const [counts, owed, received, created, exchanges] = await env.DB.batch([
      env.DB.prepare("SELECT derived_status AS status, count(*) AS n FROM shipments WHERE tenant_id = ?1 AND branch_id = ?2 AND voided_at IS NULL GROUP BY derived_status").bind(...scope),
      env.DB.prepare(`SELECT currency, count(*) AS shipments, SUM(bal) AS owed_minor FROM (SELECT s.currency, ${BALANCE} AS bal FROM shipments s WHERE s.tenant_id = ?1 AND s.branch_id = ?2 AND s.voided_at IS NULL AND s.derived_status != 'CANCELLED') WHERE bal > 0 GROUP BY currency`).bind(...scope),
      env.DB.prepare("SELECT currency, method, SUM(CASE WHEN entry_type = 'payment' THEN amount_minor ELSE -amount_minor END) AS total_minor, count(*) AS entries FROM payments WHERE tenant_id = ?1 AND branch_id = ?2 AND created_at >= ?3 GROUP BY currency, method").bind(...scope, since),
      env.DB.prepare("SELECT count(*) AS n FROM shipments WHERE tenant_id = ?1 AND branch_id = ?2 AND created_at >= ?3").bind(...scope, since),
      env.DB.prepare("SELECT kind, from_currency, to_currency, SUM(from_amount_minor) AS from_minor, SUM(to_amount_minor) AS to_minor, count(*) AS entries FROM cash_exchanges WHERE tenant_id = ?1 AND branch_id = ?2 AND created_at >= ?3 GROUP BY kind, from_currency, to_currency").bind(...scope, since)]);
    return reply({ date: nairobiToday(), status_counts: counts.results, owed_by_currency: owed.results, payments_by_currency: received.results, shipments_created: created.results[0].n, cash_exchanges: exchanges.results });
  }
  if (url.pathname === "/api/v1/view/shipments") {
    const q = `%${(url.searchParams.get("q") || "").replace(/[%_]/g, "")}%`;
    const status = (url.searchParams.get("status") || "").replace(/[^A-Z_]/g, "");
    const { results } = await env.DB.prepare(`SELECT s.id, s.ref, s.derived_status, s.currency, s.carrier, s.tracking_no, s.created_at, c.name AS customer
      FROM shipments s LEFT JOIN customers c ON c.id = s.customer_id WHERE s.tenant_id = ?1 AND s.branch_id = ?2 AND s.voided_at IS NULL AND (?4 = '' OR s.derived_status = ?4)
      AND (s.ref LIKE ?3 OR c.name LIKE ?3 OR c.phone LIKE ?3 OR s.tracking_no LIKE ?3 OR s.recipient_snapshot LIKE ?3) ORDER BY s.created_at DESC LIMIT 40`).bind(...scope, q, status).all();
    return reply({ shipments: results });
  }
  if (url.pathname === "/api/v1/view/attachment") {                             // one picture, only when asked for (it is the biggest thing the phone downloads)
    const row = await env.DB.prepare("SELECT f.data, f.mime FROM attachment_files f JOIN attachments a ON a.id = f.id WHERE f.id = ?1 AND a.tenant_id = ?2 AND a.branch_id = ?3 AND f.mime LIKE 'image/%'").bind(url.searchParams.get("id") || "", ...scope).first();
    return row ? reply({ mime: row.mime, data_b64: toB64(new Uint8Array(row.data)) }) : json(404, { message: "Not found" });
  }
  if (url.pathname === "/api/v1/view/balances") {
    const { results } = await env.DB.prepare(`SELECT ref, id, currency, customer, status, bal AS owed_minor, created_at FROM (SELECT s.id, s.ref, s.currency, s.derived_status AS status, s.created_at, c.name AS customer, ${BALANCE} AS bal
      FROM shipments s LEFT JOIN customers c ON c.id = s.customer_id WHERE s.tenant_id = ?1 AND s.branch_id = ?2 AND s.voided_at IS NULL AND s.derived_status != 'CANCELLED') WHERE bal > 0 ORDER BY currency, created_at LIMIT 100`).bind(...scope).all();
    return reply({ balances: results });
  }
  if (url.pathname === "/api/v1/view/shipment") {
    const id = url.searchParams.get("id") || "";
    const [shipment, packages, charges, payments, events, items, delivery, totals, invoices, attachments] = await env.DB.batch([
      env.DB.prepare("SELECT s.*, c.name AS customer_name, c.phone AS customer_phone FROM shipments s LEFT JOIN customers c ON c.id = s.customer_id WHERE s.id = ?1 AND s.tenant_id = ?2 AND s.branch_id = ?3").bind(id, ...scope),
      env.DB.prepare("SELECT id, package_ref, weight_g, length_mm, width_mm, height_mm, description FROM shipment_packages WHERE shipment_id = ?1 AND tenant_id = ?2 ORDER BY package_no").bind(id, me.tenant_id),
      env.DB.prepare("SELECT kind, description, amount_minor, currency FROM shipment_charges WHERE shipment_id = ?1 AND tenant_id = ?2 ORDER BY created_at").bind(id, me.tenant_id),
      env.DB.prepare("SELECT entry_type, amount_minor, currency, method, created_at FROM payments WHERE shipment_id = ?1 AND tenant_id = ?2 ORDER BY created_at").bind(id, me.tenant_id),
      env.DB.prepare("SELECT e.type, e.validation_state, e.occurred_at, e.note, u.name AS who FROM shipment_events e LEFT JOIN users u ON u.id = e.actor_user_id WHERE e.shipment_id = ?1 AND e.tenant_id = ?2 ORDER BY e.occurred_at, e.created_at").bind(id, me.tenant_id),
      env.DB.prepare(`SELECT m.manifest_no, m.carrier, m.status, m.dispatched_at, m.handed_to_name, m.handed_to_ref, m.packages_counted, count(i.id) AS packages FROM manifest_items i JOIN manifests m ON m.id = i.manifest_id
        WHERE i.shipment_id = ?1 AND i.tenant_id = ?2 AND i.removed_at IS NULL GROUP BY m.id`).bind(id, me.tenant_id),
      env.DB.prepare("SELECT receiver_name, delivered_on, note FROM delivery_confirmations WHERE shipment_id = ?1 AND tenant_id = ?2 ORDER BY created_at DESC LIMIT 1").bind(id, me.tenant_id),
      env.DB.prepare(`SELECT ${BALANCE.replaceAll("s.id", "?1")} AS bal`).bind(id),
      env.DB.prepare("SELECT invoice_no, total_minor, currency, status, issued_at, void_reason FROM invoices WHERE shipment_id = ?1 AND tenant_id = ?2 ORDER BY issued_at").bind(id, me.tenant_id),
      env.DB.prepare("SELECT id, kind, filename, mime, size_bytes, created_at FROM attachments WHERE shipment_id = ?1 AND tenant_id = ?2 ORDER BY created_at").bind(id, me.tenant_id)]);
    if (!shipment.results.length) return json(404, { message: "Not found" });
    const ship = shipment.results[0];
    const billed = charges.results.reduce((n, c) => n + c.amount_minor, 0);
    const owed = totals.results[0].bal;
    return reply({ shipment: { ref: ship.ref, status: ship.derived_status, currency: ship.currency, customer: ship.customer_name, phone: ship.customer_phone, carrier: ship.carrier, tracking_no: ship.tracking_no,
      recipient: ship.recipient_snapshot, destination: ship.destination_country, locked: Boolean(ship.locked_at) },
      packages: packages.results, charges: charges.results, payments: payments.results, events: events.results, manifests: items.results, invoices: invoices.results, attachments: attachments.results, delivery: delivery.results[0] || null,
      totals: { currency: ship.currency, billed_minor: billed, paid_minor: billed - owed, balance_minor: owed } });
  }
  if (url.pathname === "/api/v1/view/today") {                                  // kept for older pages: the same numbers as the overview
    const since = startOfTodayUtc();
    const [received, created, exchanges] = await env.DB.batch([
      env.DB.prepare("SELECT currency, method, SUM(CASE WHEN entry_type = 'payment' THEN amount_minor ELSE -amount_minor END) AS total_minor, count(*) AS entries FROM payments WHERE tenant_id = ?1 AND branch_id = ?2 AND created_at >= ?3 GROUP BY currency, method").bind(...scope, since),
      env.DB.prepare("SELECT count(*) AS n FROM shipments WHERE tenant_id = ?1 AND branch_id = ?2 AND created_at >= ?3").bind(...scope, since),
      env.DB.prepare("SELECT kind, from_currency, to_currency, SUM(from_amount_minor) AS from_minor, SUM(to_amount_minor) AS to_minor, count(*) AS entries FROM cash_exchanges WHERE tenant_id = ?1 AND branch_id = ?2 AND created_at >= ?3 GROUP BY kind, from_currency, to_currency").bind(...scope, since)]);
    return reply({ date: nairobiToday(), payments_by_currency: received.results, shipments_created: created.results[0].n, cash_exchanges: exchanges.results });
  }
  if (url.pathname === "/api/v1/view/health") {
    const devices = deviceRows.results.filter((d) => d.status === "ACTIVE").map((d) => ({ label: d.label, device_id: d.device_id, app_version: d.app_version, last_sync_at: d.last_sync_at, status: d.status, locked: isLocked(d) }));
    return reply({ devices });
  }
  return json(404, { message: "Not found" });
}

// ---- viewer accounts made from the app by the company's owner or a manager (the phone never creates or changes anything) ------------------
const badPin = (pin) => !/^\d{6}$/.test(pin) || /^(\d)\1{5}$/.test(pin) || "012345678901234567890".includes(pin) || "987654321098765432109".includes(pin);

export async function manageViewers(env, request, url, dev, bodyText) {
  const body = bodyText ? JSON.parse(bodyText) : {};
  const actor = await env.DB.prepare("SELECT * FROM users WHERE id = ?1 AND tenant_id = ?2 AND status = 'active'").bind(body.user_id || url.searchParams.get("user_id") || "", dev.tenant_id).first();
  if (!actor || !["owner", "manager"].includes(actor.role)) return json(403, { message: "Only an owner or manager can manage phone viewers." });
  const audit = (action, detail) => env.DB.prepare("INSERT INTO audit_log (id, tenant_id, branch_id, actor_user_id, device_id, action, entity_table, entity_id, detail, at) VALUES (?1,?2,?3,?4,?5,?6,'viewers','',?7,?8)")
    .bind(crypto.randomUUID(), dev.tenant_id, dev.branch_id, actor.id, dev.device_id, action, JSON.stringify(detail), nowIso());
  if (request.method === "GET") {
    const { results } = await env.DB.prepare("SELECT id, name, status FROM viewers WHERE tenant_id = ?1 AND branch_id = ?2 ORDER BY name").bind(dev.tenant_id, dev.branch_id).all();
    return json(200, { viewers: results });
  }
  if (url.pathname === "/api/v1/viewers/status") {
    const v = await env.DB.prepare("SELECT id FROM viewers WHERE id = ?1 AND tenant_id = ?2 AND branch_id = ?3").bind(body.id || "", dev.tenant_id, dev.branch_id).first();
    if (!v || !["ACTIVE", "DISABLED"].includes(body.status)) return json(400, { message: "Unknown viewer." });
    await env.DB.batch([env.DB.prepare("UPDATE viewers SET status = ?2 WHERE id = ?1").bind(v.id, body.status), audit("viewer.status", { id: v.id, status: body.status })]);
    return json(200, { ok: true });
  }
  const tenant = await env.DB.prepare("SELECT features FROM tenants WHERE id = ?1").bind(dev.tenant_id).first();
  if (JSON.parse(tenant?.features || "{}").viewer === false) return json(403, { message: "The phone viewer is switched off for this company. Ask your supplier." });
  const name = String(body.name || "").trim();
  if (!name || name.length > 60) return json(400, { message: "Write the person's name." });
  if (badPin(String(body.pin || ""))) return json(400, { message: "The viewer PIN must be 6 digits and not an easy one such as 123456 or 111111." });
  const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, "").slice(0, 12) || "viewer";
  let id = "";
  for (let attempt = 0; attempt < 6 && !id; attempt++) {
    const candidate = `${slug}${Math.floor(100 + Math.random() * 900)}`;
    if (!(await env.DB.prepare("SELECT 1 FROM viewers WHERE id = ?1").bind(candidate).first())) id = candidate;
  }
  if (!id) return json(503, { message: "Try again." });
  await env.DB.batch([env.DB.prepare("INSERT INTO viewers (id, tenant_id, branch_id, name, pin_hash, status, failed_attempts, locked_until) VALUES (?1,?2,?3,?4,?5,'ACTIVE',0,NULL)")
    .bind(id, dev.tenant_id, dev.branch_id, name, await viewerHash(env, id, String(body.pin))), audit("viewer.create", { id, name })]);
  return json(200, { id, name });
}
