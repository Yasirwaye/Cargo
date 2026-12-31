// Phase 0 prototype of the sync part of the Labuuh Cargo Worker. Local only.
import rules from "../rules.json";

const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const REF = /^([A-Z]+)-([A-Z]+)-(\d{4})-(\d{6})$/;

async function authenticate(env, request) {
  const machineId = request.headers.get("X-Machine-Id") || "";
  const row = await env.DB.prepare("SELECT * FROM devices WHERE machine_id = ?1").bind(machineId).first();
  return row && row.status === "ACTIVE" ? row : null;
}

const log = (env, dev, tbl, id, op, row) =>
  env.DB.prepare("INSERT INTO change_log (tenant_id, branch_id, tbl, row_id, op, data) VALUES (?1,?2,?3,?4,?5,?6)")
    .bind(dev.tenant_id, dev.branch_id, tbl, id, op, JSON.stringify(row));

const review = (env, dev, kind, tbl, id, field, base, current, incoming) =>
  env.DB.prepare("INSERT INTO review_items (tenant_id, branch_id, kind, entity_table, entity_id, field, base_value, current_value, incoming_value, machine_id) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10)")
    .bind(dev.tenant_id, dev.branch_id, kind, tbl, id, field, String(base ?? ""), String(current ?? ""), String(incoming ?? ""), dev.machine_id);

// ---- Planning: every mutation is decided IN MEMORY from a context read in ONE round trip, then everything is written in ONE batch.
// Why: the database is far from the branch (about 300 ms per call from Nairobi), and a free Worker may make only 50 calls.
const placeholders = (n) => Array.from({ length: n }, () => "?").join(",");

async function loadContext(env, dev, list) {
  const ids = (key) => [...new Set(list.map(key).filter(Boolean))];
  const mutationIds = ids((m) => m.mutation_id);
  const customerIds = ids((m) => (m.op === "customer.upsert" ? m.id : null));
  const shipmentIds = ids((m) => (["shipment.update"].includes(m.op) ? m.id : ["payment.add", "event.add"].includes(m.op) ? m.data?.shipment_id : null));
  const refs = ids((m) => (m.op === "shipment.create" ? m.data?.ref : null));
  const none = env.DB.prepare("SELECT 1 WHERE 0");
  const [seen, customers, shipments, blocksRows, payments] = await env.DB.batch([   // ONE round trip for all five questions
    mutationIds.length ? env.DB.prepare(`SELECT mutation_id, result FROM mutations WHERE mutation_id IN (${placeholders(mutationIds.length)})`).bind(...mutationIds) : none,
    customerIds.length ? env.DB.prepare(`SELECT * FROM customers WHERE tenant_id = ? AND id IN (${placeholders(customerIds.length)})`).bind(dev.tenant_id, ...customerIds) : none,
    shipmentIds.length + refs.length ? env.DB.prepare(`SELECT * FROM shipments WHERE tenant_id = ? AND (id IN (${placeholders(shipmentIds.length || 1)}) OR ref IN (${placeholders(refs.length || 1)}))`)
      .bind(dev.tenant_id, ...(shipmentIds.length ? shipmentIds : ["-"]), ...(refs.length ? refs : ["-"])) : none,
    refs.length ? env.DB.prepare("SELECT year, block_start, block_end FROM number_blocks WHERE machine_id = ? AND scope = 'shipment'").bind(dev.machine_id) : none,
    shipmentIds.length ? env.DB.prepare(`SELECT shipment_id, amount_minor, currency, method FROM payments WHERE shipment_id IN (${placeholders(shipmentIds.length)}) AND entry_type = 'payment' AND created_at >= datetime('now', ?)`)
      .bind(...shipmentIds, `-${rules.duplicate_payment_minutes} minutes`) : none,
  ]);
  return {
    seen: new Map(seen.results.map((r) => [r.mutation_id, r.result])),
    customers: new Map(customers.results.map((r) => [r.id, r])),
    shipments: new Map(shipments.results.map((r) => [r.id, r])),
    refs: new Set(shipments.results.map((r) => r.ref)),
    blocks: blocksRows.results,
    payments: payments.results,
  };
}

const planners = {
  "customer.upsert"(env, dev, m, ctx) {
    const current = ctx.customers.get(m.id);
    const row = current ? { ...current } : { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, name: "", phone: null, residence: "", row_rev: 0 };
    for (const f of rules.field_classes.customers.A) if (f in m.data) row[f] = m.data[f];       // field-level merge: only the fields sent change
    if (!row.name) return { statements: [], result: { status: "rejected", detail: "A customer needs a name." } };
    row.row_rev += 1;
    ctx.customers.set(row.id, row);
    return {
      statements: [env.DB.prepare("INSERT OR REPLACE INTO customers (id, tenant_id, branch_id, name, phone, residence, row_rev) VALUES (?1,?2,?3,?4,?5,?6,?7)")
        .bind(row.id, row.tenant_id, row.branch_id, row.name, row.phone, row.residence, row.row_rev), log(env, dev, "customers", row.id, "upsert", row)],
      result: { status: "applied" },
    };
  },

  "shipment.create"(env, dev, m, ctx) {
    const match = REF.exec(m.data.ref || "");
    if (!match) return { statements: [], result: { status: "rejected", detail: "Bad reference format." } };
    const owned = ctx.blocks.some((b) => b.year === Number(match[3]) && b.block_start <= Number(match[4]) && b.block_end >= Number(match[4]));
    if (!owned) return { statements: [], result: { status: "rejected", detail: "That number is not from this computer's block." } };
    if (ctx.refs.has(m.data.ref)) return { statements: [], result: { status: "rejected", detail: "Reference already used." } };
    if (!rules.currencies.includes(m.data.currency || "KES")) return { statements: [], result: { status: "rejected", detail: "Unknown currency." } };
    const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, ref: m.data.ref, customer_id: m.data.customer_id ?? null,
      weight_g: m.data.weight_g ?? 0, notes: m.data.notes ?? "", packaging_notes: "", carrier: "", tracking_no: "", price_minor: m.data.price_minor ?? 0,
      currency: m.data.currency || "KES", derived_status: "CREATED", row_rev: 1 };
    ctx.shipments.set(row.id, row);
    ctx.refs.add(row.ref);
    return {
      statements: [env.DB.prepare("INSERT INTO shipments (id, tenant_id, branch_id, ref, customer_id, weight_g, notes, packaging_notes, carrier, tracking_no, price_minor, currency, derived_status, row_rev) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,?11,?12,?13,?14)")
        .bind(row.id, row.tenant_id, row.branch_id, row.ref, row.customer_id, row.weight_g, row.notes, row.packaging_notes, row.carrier, row.tracking_no, row.price_minor, row.currency, row.derived_status, row.row_rev),
        log(env, dev, "shipments", row.id, "upsert", row)],
      result: { status: "applied" },
    };
  },

  "shipment.update"(env, dev, m, ctx) {
    const cur = ctx.shipments.get(m.id);
    if (!cur) return { statements: [], result: { status: "rejected", detail: "Unknown shipment." } };
    const A = rules.field_classes.shipments.A, B = rules.field_classes.shipments.B;
    const row = { ...cur }, statements = [], held = [];
    for (const [field, value] of Object.entries(m.data)) {
      if (A.includes(field)) row[field] = value;                       // descriptive: merged field by field
      else if (B.includes(field)) {
        const base = (m.base || {})[field];
        if (base !== undefined && String(base) !== String(cur[field])) {   // someone changed it since this editor looked
          held.push(field);
          statements.push(review(env, dev, "field_conflict", "shipments", m.id, field, base, cur[field], value));
        } else row[field] = value;
      } else return { statements: [], result: { status: "rejected", detail: `Field ${field} cannot be changed.` } };
    }
    row.row_rev += 1;
    ctx.shipments.set(row.id, row);
    // conditional on the revision we read: if anything changed it in the meantime the write does nothing and the whole push is retried
    statements.push(env.DB.prepare("UPDATE shipments SET weight_g=?2, notes=?3, packaging_notes=?4, carrier=?5, tracking_no=?6, price_minor=?7, currency=?8, row_rev=?9 WHERE id=?1 AND row_rev=?10")
      .bind(row.id, row.weight_g, row.notes, row.packaging_notes, row.carrier, row.tracking_no, row.price_minor, row.currency, row.row_rev, cur.row_rev), log(env, dev, "shipments", row.id, "upsert", row));
    return { statements, result: held.length ? { status: "held", detail: `held for review: ${held.join(", ")}` } : { status: "applied" } };
  },

  "payment.add"(env, dev, m, ctx) {
    const d = m.data;
    if (!rules.currencies.includes(d.currency)) return { statements: [], result: { status: "rejected", detail: "Unknown currency." } };
    if (!Number.isInteger(d.amount_minor) || d.amount_minor <= 0) return { statements: [], result: { status: "rejected", detail: "Amount must be a positive whole number." } };
    const entry = d.entry_type === "reversal" ? "reversal" : "payment";
    if (entry === "reversal" && !d.reverses_payment_id) return { statements: [], result: { status: "rejected", detail: "A reversal names the payment it reverses." } };
    const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, shipment_id: d.shipment_id, entry_type: entry, amount_minor: d.amount_minor,
      currency: d.currency, method: d.method || "cash", reverses_payment_id: d.reverses_payment_id ?? null };
    const statements = [env.DB.prepare("INSERT INTO payments (id, tenant_id, branch_id, shipment_id, entry_type, amount_minor, currency, method, reverses_payment_id) VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9)")
      .bind(row.id, row.tenant_id, row.branch_id, row.shipment_id, row.entry_type, row.amount_minor, row.currency, row.method, row.reverses_payment_id), log(env, dev, "payments", row.id, "insert", row)];
    let status = "applied";
    if (entry === "payment") {
      const dup = ctx.payments.some((p) => p.shipment_id === row.shipment_id && p.amount_minor === row.amount_minor && p.currency === row.currency && p.method === row.method);
      ctx.payments.push({ shipment_id: row.shipment_id, amount_minor: row.amount_minor, currency: row.currency, method: row.method });
      if (dup) { status = "flagged"; statements.push(review(env, dev, "possible_duplicate_payment", "payments", row.id, "amount_minor", "", "", row.amount_minor)); }
    }
    return { statements, result: { status } };
  },

  "event.add"(env, dev, m, ctx) {
    const ship = ctx.shipments.get(m.data.shipment_id);
    if (!ship) return { statements: [], result: { status: "rejected", detail: "Unknown shipment." } };
    const allowed = (rules.transitions[ship.derived_status] || []).includes(m.data.type);
    const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, shipment_id: ship.id, type: m.data.type, validation_state: allowed ? "accepted" : "flagged", actor: m.data.actor ?? null };
    const statements = [env.DB.prepare("INSERT INTO shipment_events (id, tenant_id, branch_id, shipment_id, type, validation_state, actor) VALUES (?1,?2,?3,?4,?5,?6,?7)")
      .bind(row.id, row.tenant_id, row.branch_id, row.shipment_id, row.type, row.validation_state, row.actor), log(env, dev, "shipment_events", row.id, "insert", row)];
    if (allowed) {
      const updated = { ...ship, derived_status: m.data.type, row_rev: ship.row_rev + 1 };
      ctx.shipments.set(ship.id, updated);
      statements.push(env.DB.prepare("UPDATE shipments SET derived_status = ?2, row_rev = ?3 WHERE id = ?1 AND row_rev = ?4").bind(ship.id, updated.derived_status, updated.row_rev, ship.row_rev), log(env, dev, "shipments", ship.id, "upsert", updated));
      return { statements, result: { status: "applied" } };
    }
    statements.push(review(env, dev, "flagged_event", "shipment_events", row.id, "type", ship.derived_status, ship.derived_status, m.data.type));
    return { statements, result: { status: "flagged", detail: `${ship.derived_status} to ${m.data.type} is not an allowed step` } };
  },
};

function plan(env, dev, m, ctx) {
  if (rules.append_only_tables.includes(m.table) && m.op.endsWith(".update"))
    return { statements: [], result: { status: "rejected", detail: "Payments and events cannot be changed. Add a reversal instead." } };
  if (!planners[m.op]) return { statements: [], result: { status: "rejected", detail: `Unknown operation ${m.op}.` } };
  return planners[m.op](env, dev, m, ctx);
}

// ---- Licence, lock, PIN reset and the read-only phone viewer (prototype) -------------------------------------
const bytes = (text) => new TextEncoder().encode(text);
const b64u = (data) => btoa(String.fromCharCode(...data)).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
const nairobiToday = () => new Date(Date.now() + 3 * 3600000).toISOString().slice(0, 10);   // the branches are in UTC+3
const PIN_RESET_WINDOW = 30 * 60;                                                          // seconds

async function signMessage(env, prefix, data) {            // Ed25519, same method as Laundry POS
  const pem = env.LICENSE_KEY.replace(/-----[^-]+-----|\s/g, "");
  const key = await crypto.subtle.importKey("pkcs8", Uint8Array.from(atob(pem), (c) => c.charCodeAt(0)), { name: "Ed25519" }, false, ["sign"]);
  const body = b64u(bytes(JSON.stringify(data)));
  const signature = new Uint8Array(await crypto.subtle.sign({ name: "Ed25519" }, key, bytes(body)));
  return `${prefix}.${body}.${b64u(signature)}`;
}

async function viewerToken(env, data) {                    // short-lived token that can ONLY be used on /view/ routes
  const key = await crypto.subtle.importKey("raw", bytes(env.LICENSE_KEY), { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);
  const body = b64u(bytes(JSON.stringify(data)));
  return `LBV1.${body}.${b64u(new Uint8Array(await crypto.subtle.sign("HMAC", key, bytes(body))))}`;
}

async function readViewerToken(env, request) {
  const [kind, body, signature] = (request.headers.get("Authorization") || "").replace("Bearer ", "").split(".");
  if (kind !== "LBV1" || !body || !signature) return null;
  const key = await crypto.subtle.importKey("raw", bytes(env.LICENSE_KEY), { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);
  const expected = b64u(new Uint8Array(await crypto.subtle.sign("HMAC", key, bytes(body))));
  if (expected !== signature) return null;
  const data = JSON.parse(atob(body.replaceAll("-", "+").replaceAll("_", "/")));
  return data.scope === "view" && data.exp > Date.now() / 1000 ? data : null;
}

const sha256 = async (text) => b64u(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes(text))));

function isLocked(lic) {                                   // the same rule the app applies on the computer itself
  if (!lic) return false;
  if (lic.status === "LOCKED") return true;
  const last = new Date(Date.parse(lic.expires_at) + lic.grace_days * 86400000).toISOString().slice(0, 10);
  return nairobiToday() > last;
}

async function licenceAnswer(env, dev) {
  const lic = await env.DB.prepare("SELECT * FROM licenses WHERE machine_id = ?1").bind(dev.machine_id).first();
  if (!lic) return json(404, { message: "No licence for this computer." });
  const answer = { token: await signMessage(env, "LBC1", { machine_id: lic.machine_id, status: lic.status, expires_at: lic.expires_at,
    grace_days: lic.grace_days, lock_level: lic.lock_level, issued_at: Date.now() / 1000 }) };
  if (lic.pin_reset_at && Date.now() / 1000 - lic.pin_reset_at < PIN_RESET_WINDOW)
    answer.pin_reset = await signMessage(env, "LBP1", { machine_id: lic.machine_id, reset_at: lic.pin_reset_at });
  return json(200, answer);
}

async function viewerRoutes(env, request, url) {
  if (request.method !== "GET" && url.pathname !== "/api/v1/view/login") return json(405, { message: "The phone viewer can only read." });
  if (url.pathname === "/api/v1/view/login") {
    const { viewer_id, pin } = await request.json();
    const row = await env.DB.prepare("SELECT * FROM viewers WHERE id = ?1 AND status = 'ACTIVE'").bind(viewer_id || "").first();
    if (!row || row.pin_hash !== (await sha256(`${row.id}:${pin}`))) return json(401, { message: "Wrong viewer or PIN." });
    return json(200, { token: await viewerToken(env, { scope: "view", viewer: row.id, exp: Date.now() / 1000 + 900 }) });
  }
  const who = await readViewerToken(env, request);
  const viewer = who && await env.DB.prepare("SELECT * FROM viewers WHERE id = ?1 AND status = 'ACTIVE'").bind(who.viewer).first();
  if (!viewer) return json(401, { message: "Sign in again." });                 // a disabled viewer is cut off at once
  if (url.pathname === "/api/v1/view/shipments") {
    const q = `%${url.searchParams.get("q") || ""}%`;
    const { results } = await env.DB.prepare("SELECT ref, derived_status, weight_g, carrier, tracking_no, currency, price_minor FROM shipments WHERE tenant_id = ?1 AND branch_id = ?2 AND ref LIKE ?3 ORDER BY ref DESC LIMIT 20")
      .bind(viewer.tenant_id, viewer.branch_id, q).all();
    return json(200, { shipments: results, as_of: new Date().toISOString() });
  }
  return json(404, { message: "Not found" });
}

async function testAdmin(env, request, url) {              // TEST_MODE only: stands in for the owner's dashboard buttons
  const body = await request.json();
  const run = (sql, ...args) => env.DB.prepare(sql).bind(...args).run();
  switch (url.pathname) {
    case "/admin/test/license":
      await run("INSERT OR REPLACE INTO licenses (machine_id, status, expires_at, grace_days, lock_level, pin_reset_at) VALUES (?1,?2,?3,?4,?5,(SELECT pin_reset_at FROM licenses WHERE machine_id = ?1))",
        body.machine_id, body.status || "ACTIVE", body.expires_at, body.grace_days ?? 0, body.lock_level || "B"); break;
    case "/admin/test/reset-pin": await run("UPDATE licenses SET pin_reset_at = ?1 WHERE machine_id = ?2", body.at ?? Date.now() / 1000, body.machine_id); break;
    case "/admin/test/viewer":
      await run("INSERT OR REPLACE INTO viewers (id, tenant_id, branch_id, name, pin_hash, status) VALUES (?1,?2,?3,?4,?5,'ACTIVE')",
        body.id, body.tenant_id, body.branch_id, body.name, await sha256(`${body.id}:${body.pin}`)); break;
    case "/admin/test/viewer-status": await run("UPDATE viewers SET status = ?1 WHERE id = ?2", body.status, body.id); break;
    default: return json(404, { message: "Not found" });
  }
  return json(200, { ok: true });
}

async function push(env, request, dev) {
  if (isLocked(await env.DB.prepare("SELECT * FROM licenses WHERE machine_id = ?1").bind(dev.machine_id).first()))
    return json(403, { locked: true, message: "This computer is locked. Changes are kept on the computer and sent when it is unlocked." });
  const body = await request.json();
  const list = body.mutations || [];
  if (list.length > rules.max_mutations_per_push) return json(413, { message: "Too many mutations in one push." });
  const record = (m, result) => env.DB.prepare("INSERT INTO mutations (mutation_id, machine_id, result) VALUES (?1,?2,?3)").bind(m.mutation_id, dev.machine_id, JSON.stringify(result));
  const touch = env.DB.prepare("UPDATE devices SET last_sync_at = datetime('now') WHERE machine_id = ?1").bind(dev.machine_id);

  const planAll = async (subset) => {                          // read once, decide in memory, return what to write
    const ctx = await loadContext(env, dev, subset);
    const results = [], statements = [], done = new Set();
    for (const m of subset) {
      if (ctx.seen.has(m.mutation_id) || done.has(m.mutation_id)) {
        const stored = ctx.seen.get(m.mutation_id);
        results.push({ mutation_id: m.mutation_id, ...(stored ? JSON.parse(stored) : { status: "applied" }), duplicate: true });
        continue;
      }
      done.add(m.mutation_id);
      const outcome = plan(env, dev, m, ctx);
      statements.push(...outcome.statements, record(m, outcome.result));
      results.push({ mutation_id: m.mutation_id, ...outcome.result });
    }
    return { results, statements };
  };

  let results;
  try {
    const all = await planAll(list);                             // FAST PATH: 2 database round trips for the whole push
    await env.DB.batch([...all.statements, touch]);
    results = all.results;
  } catch (error) {
    // Something unexpected (a clash with another computer at the same moment): redo it one change at a time, each saved on its own.
    results = [];
    for (const m of list) {
      try {
        const one = await planAll([m]);
        await env.DB.batch(one.statements);
        results.push(...one.results);
      } catch (inner) {
        results.push({ mutation_id: m.mutation_id, status: "retry", detail: "Could not be saved just now, it will be sent again." });
      }
    }
    await touch.run();
  }
  if (env.TEST_MODE === "1" && request.headers.get("X-Test-Drop-After-Commit") === "1")
    return json(500, { message: "test: the answer was lost after the server saved everything" });
  return json(200, { results });
}

async function pull(env, url, dev) {
  const since = Number(url.searchParams.get("since") || 0);
  const { results } = await env.DB.prepare("SELECT seq, tbl, row_id, op, data FROM change_log WHERE seq > ?1 AND tenant_id = ?2 AND branch_id = ?3 ORDER BY seq LIMIT 200")
    .bind(since, dev.tenant_id, dev.branch_id).all();
  return json(200, { changes: results.map((r) => ({ ...r, data: JSON.parse(r.data) })), more: results.length === 200 });
}

async function blocks(env, request, dev) {
  if (isLocked(await env.DB.prepare("SELECT * FROM licenses WHERE machine_id = ?1").bind(dev.machine_id).first()))
    return json(403, { locked: true, message: "This computer is locked." });
  const { scope = "shipment", year, size = 300 } = await request.json();
  for (let attempt = 0; attempt < 3; attempt++) {                // a clash with another computer is retried
    const last = await env.DB.prepare("SELECT MAX(block_end) AS e FROM number_blocks WHERE tenant_id=?1 AND branch_id=?2 AND scope=?3 AND year=?4").bind(dev.tenant_id, dev.branch_id, scope, year).first();
    const start = (last && last.e ? last.e : 0) + 1, end = start + size - 1;
    try {
      await env.DB.prepare("INSERT INTO number_blocks (tenant_id, branch_id, machine_id, scope, year, block_start, block_end) VALUES (?1,?2,?3,?4,?5,?6,?7)").bind(dev.tenant_id, dev.branch_id, dev.machine_id, scope, year, start, end).run();
      return json(200, { start, end });
    } catch (e) { /* unique clash: try again */ }
  }
  return json(503, { message: "Could not allocate a block, try again." });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/health") return json(200, { ok: true });
    if (url.pathname.startsWith("/api/v1/view/")) return viewerRoutes(env, request, url);   // never reaches the write routes
    if (url.pathname.startsWith("/admin/test/") && env.TEST_MODE === "1") return testAdmin(env, request, url);
    const dev = await authenticate(env, request);
    if (!dev) return json(401, { message: "Unknown or inactive computer." });
    if (request.method === "POST" && url.pathname === "/api/v1/push") return push(env, request, dev);
    if (request.method === "GET" && url.pathname === "/api/v1/pull") return pull(env, url, dev);
    if (request.method === "GET" && url.pathname === "/api/v1/license") return licenceAnswer(env, dev);
    if (request.method === "POST" && url.pathname === "/api/v1/blocks") return blocks(env, request, dev);
    return json(404, { message: "Not found" });
  },
};
