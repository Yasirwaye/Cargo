// Sync: push (changes from a PC), pull (changes from the others), number blocks.
//
// Design rule learned in Phase 0: the database is about 300 ms away from Nairobi, and a free Worker may make only 50 calls.
// So a push is: ONE batch of reads  ->  every change decided IN MEMORY  ->  ONE batch of writes.
import { isLocked } from "./auth.js";
import { json, nowIso, placeholders, rules } from "./lib.js";

const REF = /^([A-Z]+)-([A-Z]+)-(\d{4})-(\d{6})$/;
const reject = (detail) => ({ statements: [], result: { status: "rejected", detail } });
const done = (statements, result = { status: "applied" }) => ({ statements, result });

// ---- statement helpers ----------------------------------------------------------------------------------------
const log = (env, dev, tbl, id, op, row) =>
  env.DB.prepare("INSERT INTO change_log (tenant_id, branch_id, tbl, row_id, op, data) VALUES (?1,?2,?3,?4,?5,?6)")
    .bind(dev.tenant_id, row.branch_id || dev.branch_id, tbl, id, op, JSON.stringify(row));

const insertRow = (env, dev, tbl, row) => {
  const columns = Object.keys(row);
  return [env.DB.prepare(`INSERT INTO ${tbl} (${columns.join(",")}) VALUES (${placeholders(columns.length)})`).bind(...columns.map((c) => row[c])), log(env, dev, tbl, row.id, "upsert", row)];
};

// A write that is only valid if nobody changed the row since we read it. If it changed nothing, the guard cancels the WHOLE batch
// and the push is redone change by change from fresh data.
const guardedUpdate = (env, dev, tbl, current, changes) => {
  const next = { ...current, ...changes, row_rev: current.row_rev + 1 };
  const columns = [...Object.keys(changes), "row_rev"];
  return [
    env.DB.prepare(`UPDATE ${tbl} SET ${columns.map((c, i) => `${c} = ?${i + 1}`).join(", ")} WHERE id = ?${columns.length + 1} AND tenant_id = ?${columns.length + 2} AND row_rev = ?${columns.length + 3}`)
      .bind(...columns.map((c) => next[c]), current.id, dev.tenant_id, current.row_rev),
    env.DB.prepare("INSERT INTO _guard (ok) VALUES (CASE WHEN changes() = 1 THEN 1 END)"),
    log(env, dev, tbl, current.id, "upsert", next),
  ];
};

const review = (env, dev, m, kind, tbl, id, field, base, current, incoming) => {
  const row = { id: crypto.randomUUID(), tenant_id: dev.tenant_id, branch_id: dev.branch_id, kind, entity_table: tbl, entity_id: id, field,
    base_value: String(base ?? ""), current_value: String(current ?? ""), incoming_value: String(incoming ?? ""), mutation_id: m.mutation_id, device_id: dev.device_id,
    submitted_by: m.user_id ?? null, status: "open", resolution_note: "", resolved_by: null, resolved_at: null, created_at: nowIso(), row_rev: 1 };
  return insertRow(env, dev, "review_items", row);
};

// Merge a set of field changes into a row: descriptive fields (class A) always merge; sensitive fields (class B) are HELD for a
// manager when someone else changed them since this editor looked.
function mergeFields(env, dev, m, tbl, current, data, base) {
  const classes = rules.field_classes[tbl];
  const changes = {}, held = [], statements = [];
  for (const [field, value] of Object.entries(data)) {
    if (classes.A.includes(field)) changes[field] = value;
    else if (classes.B.includes(field)) {
      if (base[field] !== undefined && String(base[field]) !== String(current[field])) {
        held.push(field);
        statements.push(...review(env, dev, m, "field_conflict", tbl, current.id, field, base[field], current[field], value));
      } else changes[field] = value;
    } else return { error: `Field ${field} cannot be changed.` };
  }
  return { changes, held, statements };
}

// ---- reading the context in ONE round trip ---------------------------------------------------------------------
async function loadContext(env, dev, list) {
  const ids = (pick) => [...new Set(list.map(pick).flat().filter(Boolean))];
  const mutationIds = ids((m) => m.mutation_id);
  const userIds = ids((m) => [m.user_id, m.op === "user.upsert" || m.op === "user.set_pin" ? m.id : null]);
  const customerIds = ids((m) => (m.op === "customer.upsert" ? m.id : null));
  const shipmentIds = ids((m) => (m.op === "shipment.update" ? m.id : ["package.upsert", "charge.add", "payment.add", "event.add", "review.resolve"].includes(m.op) ? m.data?.shipment_id : null));
  const refs = ids((m) => (m.op === "shipment.create" ? m.data?.ref : null));
  const packageIds = ids((m) => (m.op === "package.upsert" ? m.id : null));
  const reversedIds = ids((m) => (m.op === "payment.add" ? m.data?.reverses_payment_id : null));
  const none = env.DB.prepare("SELECT 1 WHERE 0");
  const t = dev.tenant_id;
  const reviewIds = ids((m) => (m.op === "review.resolve" ? m.id : null));
  const ENTITY_TABLES = ["shipments", "shipment_packages", "customers", "shipment_events", "payments"];
  const entityAsks = list.filter((m) => m.op === "review.resolve" && ENTITY_TABLES.includes(m.data?.entity_table) && m.data?.entity_id)
    .map((m) => [m.data.entity_table, m.data.entity_id]);
  const entityQueries = entityAsks.map(([table, id]) => env.DB.prepare(`SELECT * FROM ${table} WHERE id = ? AND tenant_id = ?`).bind(id, t));
  const [seen, users, customers, shipments, packages, blocks, recentPayments, reversed, reviews, ...entityRows] = await env.DB.batch([
    mutationIds.length ? env.DB.prepare(`SELECT mutation_id, result FROM mutations WHERE mutation_id IN (${placeholders(mutationIds.length)})`).bind(...mutationIds) : none,
    userIds.length ? env.DB.prepare(`SELECT * FROM users WHERE tenant_id = ? AND id IN (${placeholders(userIds.length)})`).bind(t, ...userIds) : none,
    customerIds.length ? env.DB.prepare(`SELECT * FROM customers WHERE tenant_id = ? AND id IN (${placeholders(customerIds.length)})`).bind(t, ...customerIds) : none,
    shipmentIds.length + refs.length ? env.DB.prepare(`SELECT * FROM shipments WHERE tenant_id = ? AND (id IN (${placeholders(shipmentIds.length || 1)}) OR ref IN (${placeholders(refs.length || 1)}))`)
      .bind(t, ...(shipmentIds.length ? shipmentIds : ["-"]), ...(refs.length ? refs : ["-"])) : none,
    packageIds.length + shipmentIds.length ? env.DB.prepare(`SELECT * FROM shipment_packages WHERE tenant_id = ? AND (id IN (${placeholders(packageIds.length || 1)}) OR shipment_id IN (${placeholders(shipmentIds.length || 1)}))`)
      .bind(t, ...(packageIds.length ? packageIds : ["-"]), ...(shipmentIds.length ? shipmentIds : ["-"])) : none,
    refs.length ? env.DB.prepare("SELECT year, block_start, block_end FROM number_blocks WHERE scope = 'shipment' AND (device_id = ?1 OR device_id IN (SELECT device_id FROM devices WHERE tenant_id = ?2 AND branch_id = ?3 AND status = 'REVOKED'))")
      .bind(dev.device_id, dev.tenant_id, dev.branch_id) : none,
    shipmentIds.length ? env.DB.prepare(`SELECT shipment_id, amount_minor, currency, method FROM payments WHERE tenant_id = ? AND shipment_id IN (${placeholders(shipmentIds.length)}) AND entry_type = 'payment' AND created_at >= ?`)
      .bind(t, ...shipmentIds, new Date(Date.now() - rules.duplicate_payment_minutes * 60000).toISOString()) : none,
    reversedIds.length ? env.DB.prepare(`SELECT p.id, p.shipment_id, p.amount_minor, p.currency, p.entry_type, (SELECT count(*) FROM payments r WHERE r.reverses_payment_id = p.id) AS reversals FROM payments p WHERE p.tenant_id = ? AND p.id IN (${placeholders(reversedIds.length)})`)
      .bind(t, ...reversedIds) : none,
    reviewIds.length ? env.DB.prepare(`SELECT * FROM review_items WHERE tenant_id = ? AND id IN (${placeholders(reviewIds.length)})`).bind(t, ...reviewIds) : none,
    ...entityQueries,
  ]);
  const packagesByNo = new Set(packages.results.map((p) => `${p.shipment_id}#${p.package_no}`));
  return {
    seen: new Map(seen.results.map((r) => [r.mutation_id, r.result])),
    users: new Map(users.results.map((r) => [r.id, r])),
    customers: new Map(customers.results.map((r) => [r.id, r])),
    shipments: new Map(shipments.results.map((r) => [r.id, r])),
    refs: new Set(shipments.results.map((r) => r.ref)),
    packages: new Map(packages.results.map((r) => [r.id, r])),
    packagesByNo,
    blocks: blocks.results,
    payments: recentPayments.results,
    reversible: new Map(reversed.results.map((r) => [r.id, r])),
    reviews: new Map(reviews.results.map((r) => [r.id, r])),
    entities: new Map(entityAsks.map(([table, id], i) => [`${table}:${id}`, entityRows[i].results[0]]).filter(([, row]) => row)),
  };
}

// ---- the planners: each one decides a single change from the in-memory context -----------------------------------
const planners = {
  "customer.upsert"(env, dev, m, ctx, actor) {
    const current = ctx.customers.get(m.id);
    const fields = {};
    for (const f of rules.field_classes.customers.A) if (f in m.data) fields[f] = m.data[f];
    const stamp = nowIso();
    if (!current) {
      if (!fields.name) return reject("A customer needs a name.");
      const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, name: "", phone: null, phone_normalized: null, email: null, residence: "", notes: "",
        created_by: actor.id, created_at: stamp, updated_at: stamp, row_rev: 1, ...fields };
      ctx.customers.set(row.id, row);
      return done(insertRow(env, dev, "customers", row));
    }
    if ("name" in fields && !fields.name) return reject("A customer needs a name.");
    const statements = guardedUpdate(env, dev, "customers", current, { ...fields, updated_at: stamp });
    ctx.customers.set(current.id, { ...current, ...fields, updated_at: stamp, row_rev: current.row_rev + 1 });
    return done(statements);
  },

  "shipment.create"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const match = REF.exec(d.ref || "");
    if (!match) return reject("Bad reference format.");
    const owned = ctx.blocks.some((b) => b.year === Number(match[3]) && b.block_start <= Number(match[4]) && b.block_end >= Number(match[4]));
    if (!owned) return reject("That number is not from this computer's block.");
    if (ctx.refs.has(d.ref)) return reject("Reference already used.");
    if (!rules.currencies.includes(d.currency || "KES")) return reject("Unknown currency.");
    const stamp = nowIso();
    const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, ref: d.ref, customer_id: d.customer_id ?? null,
      sender_snapshot: d.sender_snapshot ?? "{}", recipient_snapshot: d.recipient_snapshot ?? "{}", destination_country: d.destination_country ?? "",
      contents_category: d.contents_category ?? "", declared_value_minor: d.declared_value_minor ?? 0, currency: d.currency || "KES", carrier: "", carrier_service: "",
      tracking_no: "", notes: d.notes ?? "", packaging_notes: "", derived_status: "CREATED", created_by: actor.id, created_at: stamp, voided_at: null, void_reason: "", row_rev: 1 };
    ctx.shipments.set(row.id, row);
    ctx.refs.add(row.ref);
    const created = { id: crypto.randomUUID(), tenant_id: dev.tenant_id, branch_id: dev.branch_id, shipment_id: row.id, package_id: null, type: "CREATED", validation_state: "accepted",
      actor_user_id: actor.id, device_id: dev.device_id, note: "", occurred_at: m.device_time || stamp, created_at: stamp };
    return done([...insertRow(env, dev, "shipments", row), ...insertRow(env, dev, "shipment_events", created)]);
  },

  "shipment.update"(env, dev, m, ctx) {
    const current = ctx.shipments.get(m.id);
    if (!current) return reject("Unknown shipment.");
    if (current.voided_at) return reject("This shipment was cancelled.");
    const merged = mergeFields(env, dev, m, "shipments", current, m.data || {}, m.base || {});
    if (merged.error) return reject(merged.error);
    if ("currency" in merged.changes && !rules.currencies.includes(merged.changes.currency)) return reject("Unknown currency.");
    const statements = [...merged.statements];
    if (Object.keys(merged.changes).length) {
      statements.push(...guardedUpdate(env, dev, "shipments", current, merged.changes));
      ctx.shipments.set(current.id, { ...current, ...merged.changes, row_rev: current.row_rev + 1 });
    }
    return done(statements, merged.held.length ? { status: "held", detail: `held for review: ${merged.held.join(", ")}` } : { status: "applied" });
  },

  "package.upsert"(env, dev, m, ctx) {
    const current = ctx.packages.get(m.id);
    const d = m.data || {};
    if (!current) {
      const ship = ctx.shipments.get(d.shipment_id);
      if (!ship) return reject("Unknown shipment.");
      if (!Number.isInteger(d.package_no) || d.package_no < 1) return reject("A package needs a number.");
      if (d.package_ref !== `${ship.ref}-P${String(d.package_no).padStart(2, "0")}`) return reject("The package reference does not match its shipment.");
      if (ctx.packagesByNo.has(`${ship.id}#${d.package_no}`)) return reject("That package number already exists on this shipment.");
      const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, shipment_id: ship.id, package_no: d.package_no, package_ref: d.package_ref,
        weight_g: d.weight_g ?? 0, length_mm: d.length_mm ?? 0, width_mm: d.width_mm ?? 0, height_mm: d.height_mm ?? 0, description: d.description ?? "",
        packaging_type: d.packaging_type ?? "", fragile: d.fragile ? 1 : 0, created_at: nowIso(), voided_at: null, row_rev: 1 };
      if ([row.weight_g, row.length_mm, row.width_mm, row.height_mm].some((n) => !Number.isInteger(n) || n < 0)) return reject("Weight and size must be whole numbers.");
      ctx.packages.set(row.id, row);
      ctx.packagesByNo.add(`${ship.id}#${d.package_no}`);
      return done(insertRow(env, dev, "shipment_packages", row));
    }
    const { shipment_id: ignoredShipment, package_no: ignoredNo, package_ref: ignoredRef, ...editable } = d;
    const merged = mergeFields(env, dev, m, "shipment_packages", current, editable, m.base || {});
    if (merged.error) return reject(merged.error);
    for (const f of ["weight_g", "length_mm", "width_mm", "height_mm"]) if (f in merged.changes && (!Number.isInteger(merged.changes[f]) || merged.changes[f] < 0)) return reject("Weight and size must be whole numbers.");
    const statements = [...merged.statements];
    if (Object.keys(merged.changes).length) {
      statements.push(...guardedUpdate(env, dev, "shipment_packages", current, merged.changes));
      ctx.packages.set(current.id, { ...current, ...merged.changes, row_rev: current.row_rev + 1 });
    }
    return done(statements, merged.held.length ? { status: "held", detail: `held for review: ${merged.held.join(", ")}` } : { status: "applied" });
  },

  "charge.add"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const ship = ctx.shipments.get(d.shipment_id);
    if (!ship) return reject("Unknown shipment.");
    if (!["freight", "packaging", "insurance", "discount", "other"].includes(d.kind)) return reject("Unknown charge type.");
    if (!Number.isInteger(d.amount_minor) || d.amount_minor === 0) return reject("A charge is a whole number that is not zero.");
    if ((d.kind === "discount") !== (d.amount_minor < 0)) return reject("A discount is negative and everything else is positive.");
    if (d.currency !== ship.currency) return reject("A charge must be in the shipment's currency.");
    const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, shipment_id: ship.id, kind: d.kind, description: d.description ?? "", amount_minor: d.amount_minor,
      currency: d.currency, created_by: actor.id, approved_by: d.approved_by ?? null, created_at: nowIso() };
    return done(insertRow(env, dev, "shipment_charges", row));
  },

  "payment.add"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const ship = ctx.shipments.get(d.shipment_id);
    if (!ship) return reject("Unknown shipment.");
    if (!rules.currencies.includes(d.currency)) return reject("Unknown currency.");
    if (!Number.isInteger(d.amount_minor) || d.amount_minor <= 0) return reject("Amount must be a positive whole number.");
    const entry = d.entry_type === "reversal" ? "reversal" : "payment";
    const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, shipment_id: ship.id, entry_type: entry, amount_minor: d.amount_minor, currency: d.currency,
      method: d.method || "cash", reference: d.reference ?? "", receipt_no: d.receipt_no ?? null, rate_to_shipment_ccy: d.rate_to_shipment_ccy ?? null,
      amount_in_shipment_ccy_minor: d.amount_in_shipment_ccy_minor ?? null, reverses_payment_id: null, reason: d.reason ?? "", received_by: actor.id, approved_by: d.approved_by ?? null, created_at: nowIso() };
    if (d.currency !== ship.currency && (!d.rate_to_shipment_ccy || !Number.isInteger(d.amount_in_shipment_ccy_minor)))
      return reject("A payment in another currency needs the rate that was used and the amount it comes to.");
    if (entry === "reversal") {
      if (!rules.reversal_roles.includes(actor.role)) return reject("Only a manager or accountant can reverse a payment.");
      const original = ctx.reversible.get(d.reverses_payment_id);
      if (!original || original.entry_type !== "payment" || original.shipment_id !== ship.id) return reject("A reversal must name a payment on the same shipment.");
      if (original.reversals > 0) return reject("That payment was already reversed.");
      if (original.amount_minor !== d.amount_minor || original.currency !== d.currency) return reject("A reversal must match the payment it reverses.");
      if (!d.reason) return reject("A reversal needs a reason.");
      row.reverses_payment_id = d.reverses_payment_id;
      original.reversals += 1;
      return done(insertRow(env, dev, "payments", row));
    }
    const duplicate = ctx.payments.some((p) => p.shipment_id === row.shipment_id && p.amount_minor === row.amount_minor && p.currency === row.currency && p.method === row.method);
    ctx.payments.push({ shipment_id: row.shipment_id, amount_minor: row.amount_minor, currency: row.currency, method: row.method });
    ctx.reversible.set(row.id, { id: row.id, shipment_id: ship.id, amount_minor: row.amount_minor, currency: row.currency, entry_type: "payment", reversals: 0 });
    const statements = insertRow(env, dev, "payments", row);
    if (duplicate) {
      statements.push(...review(env, dev, m, "possible_duplicate_payment", "payments", row.id, "amount_minor", "", "", row.amount_minor));
      return done(statements, { status: "flagged", detail: "possible duplicate payment" });
    }
    return done(statements);
  },

  "event.add"(env, dev, m, ctx, actor) {
    const ship = ctx.shipments.get(m.data?.shipment_id);
    if (!ship) return reject("Unknown shipment.");
    const type = m.data.type;
    const allowed = (rules.transitions[ship.derived_status] || []).includes(type);
    const stamp = nowIso();
    const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, shipment_id: ship.id, package_id: m.data.package_id ?? null, type, validation_state: allowed ? "accepted" : "flagged",
      actor_user_id: actor.id, device_id: dev.device_id, note: m.data.note ?? "", occurred_at: m.device_time || stamp, created_at: stamp };
    const statements = insertRow(env, dev, "shipment_events", row);
    if (allowed) {                                       // the event is a fact either way; only an allowed step moves the status
      statements.push(...guardedUpdate(env, dev, "shipments", ship, { derived_status: type }));
      ctx.shipments.set(ship.id, { ...ship, derived_status: type, row_rev: ship.row_rev + 1 });
      return done(statements);
    }
    statements.push(...review(env, dev, m, "flagged_event", "shipment_events", row.id, "type", ship.derived_status, ship.derived_status, type));
    return done(statements, { status: "flagged", detail: `${ship.derived_status} to ${type} is not an allowed step` });
  },

  "rate.set"(env, dev, m, ctx, actor) {
    const text = String(m.data?.usd_in_kes ?? "");
    const value = Number(text);
    if (!/^\d{1,5}(\.\d{1,8})?$/.test(text) || !(value >= 1 && value <= 10000)) return reject("That is not a believable USD to KES rate.");
    if (!/^\d{4}-\d{2}-\d{2}$/.test(m.data?.rate_date ?? "")) return reject("A rate needs a date.");
    return done(insertRow(env, dev, "exchange_rates", { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, rate_date: m.data.rate_date, usd_in_kes: text, set_by: actor.id, created_at: nowIso() }));
  },

  "review.resolve"(env, dev, m, ctx, actor) {
    const item = ctx.reviews.get(m.id);
    if (!item) return reject("Unknown review item.");
    if (item.status !== "open") return reject("This item was already decided.");
    const decision = m.data?.decision;
    if (!["accept", "reject"].includes(decision)) return reject("Choose accept or keep.");
    const statements = [];
    if (decision === "accept" && item.kind === "field_conflict") {         // the manager says: the held value is the right one
      const entity = ctx.entities.get(`${item.entity_table}:${item.entity_id}`);
      const classes = rules.field_classes[item.entity_table];
      if (!entity || !classes || !classes.B.includes(item.field)) return reject("This item does not match its record.");
      const numeric = ["weight_g", "length_mm", "width_mm", "height_mm", "declared_value_minor"].includes(item.field);
      statements.push(...guardedUpdate(env, dev, item.entity_table, entity, { [item.field]: numeric ? Number(item.incoming_value) : item.incoming_value }));
    } else if (decision === "accept" && item.kind === "flagged_event") {   // the manager says: this step really happened
      const event = ctx.entities.get(`shipment_events:${item.entity_id}`);
      const ship = event && ctx.shipments.get(event.shipment_id);
      if (!event || !ship) return reject("This item does not match its record.");
      statements.push(...guardedUpdate(env, dev, "shipments", ship, { derived_status: event.type }));
      statements.push(env.DB.prepare("UPDATE shipment_events SET validation_state = 'accepted' WHERE id = ?1").bind(event.id), log(env, dev, "shipment_events", event.id, "upsert", { ...event, validation_state: "accepted" }));
    }
    statements.push(...guardedUpdate(env, dev, "review_items", item, { status: decision === "accept" ? "accepted" : "rejected", resolution_note: String(m.data.note ?? ""), resolved_by: actor.id, resolved_at: nowIso() }));
    return done(statements);
  },

  "user.set_pin"(env, dev, m, ctx, actor) {
    const target = ctx.users.get(m.id);
    if (!target) return reject("Unknown user.");
    if (actor.id !== target.id) {                        // changing someone ELSE's PIN is a manager's job, and always leaves it temporary
      if (!["owner", "manager"].includes(actor.role)) return reject("Only a manager can reset someone else's PIN.");
      if (target.role === "owner" && actor.role !== "owner") return reject("Only an owner can reset an owner's PIN.");
    }
    const pinHash = m.data?.pin_hash;
    if (typeof pinHash !== "string" || !/^[0-9a-f]{32}\$[0-9a-f]{64}$/.test(pinHash)) return reject("That PIN is not valid.");
    const changes = { pin_hash: pinHash, must_change_pin: actor.id === target.id ? 0 : 1 };
    ctx.users.set(target.id, { ...target, ...changes, row_rev: target.row_rev + 1 });
    return done(guardedUpdate(env, dev, "users", target, changes));
  },

  "user.upsert"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const current = ctx.users.get(m.id);
    if (d.role === "owner" && actor.role !== "owner") return reject("Only an owner can make an owner.");
    if (current && current.role === "owner" && actor.role !== "owner") return reject("Only an owner can change an owner.");
    const fields = {};
    for (const f of ["name", "role", "status", "pin_hash", "must_change_pin"]) if (f in d) fields[f] = d[f];
    if (fields.role && !["owner", "manager", "counter", "warehouse", "accountant"].includes(fields.role)) return reject("Unknown role.");
    if (!current) {
      if (!fields.name || !fields.role) return reject("A user needs a name and a role.");
      const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, name: "", role: "counter", pin_hash: "", must_change_pin: 0, status: "active", created_at: nowIso(), row_rev: 1, ...fields };
      ctx.users.set(row.id, row);
      return done(insertRow(env, dev, "users", row));
    }
    ctx.users.set(current.id, { ...current, ...fields, row_rev: current.row_rev + 1 });
    return done(guardedUpdate(env, dev, "users", current, fields));
  },
};

function plan(env, dev, m, ctx) {
  const allowedRoles = rules.op_roles[m.op];
  if (!allowedRoles) return reject(`Unknown operation ${m.op}.`);
  const actor = ctx.users.get(m.user_id);
  if (!actor || actor.tenant_id !== dev.tenant_id || actor.status !== "active") return reject("Unknown or switched-off user.");
  if (!allowedRoles.includes(actor.role)) return reject("This user's role may not do that.");
  const outcome = planners[m.op](env, dev, m, ctx, actor);
  if (outcome.result.status !== "rejected")           // an audit entry for everything that was accepted in any form
    outcome.statements.push(...insertRow(env, dev, "audit_log", { id: crypto.randomUUID(), tenant_id: dev.tenant_id, branch_id: dev.branch_id, actor_user_id: actor.id, device_id: dev.device_id,
      action: m.op, entity_table: "", entity_id: m.id, detail: JSON.stringify({ status: outcome.result.status, mutation: m.mutation_id }), at: nowIso() }).slice(0, 1));
  return outcome;
}

// ---- push ------------------------------------------------------------------------------------------------------
export async function push(env, request, dev, bodyText) {
  if (isLocked(dev)) return json(403, { locked: true, message: "This computer is locked. Changes stay on the computer and are sent when it is unlocked." });
  const list = (JSON.parse(bodyText).mutations || []);
  if (list.length > rules.max_mutations_per_push) return json(413, { message: "Too many changes in one push." });
  const record = (m, result) => env.DB.prepare("INSERT INTO mutations (mutation_id, device_id, result) VALUES (?1,?2,?3)").bind(m.mutation_id, dev.device_id, JSON.stringify(result));
  const touch = env.DB.prepare("UPDATE devices SET last_sync_at = ?2 WHERE device_id = ?1").bind(dev.device_id, nowIso());
  const cleanup = env.DB.prepare("DELETE FROM _guard");

  const planAll = async (subset) => {
    const ctx = await loadContext(env, dev, subset);
    if (env.TEST_MODE === "1" && request.headers.get("X-Test-Pause-Ms-After-Read") && subset.length > 1)   // lets a test make two pushes overlap
      await new Promise((r) => setTimeout(r, Number(request.headers.get("X-Test-Pause-Ms-After-Read"))));
    const results = [], statements = [], seenHere = new Set();
    for (const m of subset) {
      if (ctx.seen.has(m.mutation_id) || seenHere.has(m.mutation_id)) {
        const stored = ctx.seen.get(m.mutation_id);
        results.push({ mutation_id: m.mutation_id, ...(stored ? JSON.parse(stored) : { status: "applied" }), duplicate: true });
        continue;
      }
      seenHere.add(m.mutation_id);
      const outcome = plan(env, dev, m, ctx);
      statements.push(...outcome.statements, record(m, outcome.result));
      results.push({ mutation_id: m.mutation_id, ...outcome.result });
    }
    return { results, statements };
  };

  let results;
  try {
    const all = await planAll(list);                    // FAST PATH: two database round trips for the whole push
    await env.DB.batch([...all.statements, touch, cleanup]);
    results = all.results;
  } catch (error) {
    // Something changed under us (another computer at the same moment) or one change is unsavable. Redo one change at a time from fresh data.
    results = [];
    for (const m of list) {
      try {
        const one = await planAll([m]);
        await env.DB.batch([...one.statements, cleanup]);
        results.push(...one.results);
      } catch (inner) {
        if ((m.attempt || 0) >= 2) {                    // a change that fails every time must not be retried forever
          const result = { status: "rejected", detail: "This change could not be saved after several tries. Please tell your supplier." };
          try { await record(m, result).run(); } catch (ignored) { /* already recorded */ }
          results.push({ mutation_id: m.mutation_id, ...result });
        } else results.push({ mutation_id: m.mutation_id, status: "retry", detail: "Could not be saved just now; it will be sent again." });
      }
    }
    await touch.run();
  }
  if (env.TEST_MODE === "1" && request.headers.get("X-Test-Drop-After-Commit") === "1")
    return json(500, { message: "test: the answer was lost after the server saved everything" });
  return json(200, { results, server_time: nowIso() });
}

// ---- pull and number blocks --------------------------------------------------------------------------------------
export async function pull(env, url, dev) {
  const since = Number(url.searchParams.get("since") || 0);
  const { results } = await env.DB.prepare(`SELECT seq, tbl, row_id, op, data FROM change_log WHERE tenant_id = ?1 AND branch_id = ?2 AND seq > ?3 AND tbl IN (${placeholders(rules.synced_tables.length)}) ORDER BY seq LIMIT 200`)
    .bind(dev.tenant_id, dev.branch_id, since, ...rules.synced_tables).all();
  return json(200, { changes: results.map((r) => ({ ...r, data: JSON.parse(r.data) })), more: results.length === 200, server_time: nowIso() });
}

export async function row(env, url, dev) {             // the server's own copy of one row, for a PC whose change was not applied as it expected
  const table = url.searchParams.get("table"), id = url.searchParams.get("id") || "";
  if (!rules.synced_tables.includes(table)) return json(400, { message: "Unknown table." });
  const found = await env.DB.prepare(`SELECT * FROM ${table} WHERE id = ?1 AND tenant_id = ?2 AND branch_id = ?3`).bind(id, dev.tenant_id, dev.branch_id).first();
  return json(200, { row: found || null });
}

export async function blocks(env, dev, bodyText) {
  if (isLocked(dev)) return json(403, { locked: true, message: "This computer is locked." });
  const { scope = "shipment", year, size = rules.block_size_default } = JSON.parse(bodyText);
  if (!Number.isInteger(year) || !Number.isInteger(size) || size < 1 || size > 1000) return json(400, { message: "Bad request." });
  for (let attempt = 0; attempt < 4; attempt++) {       // a clash with another computer at the same moment is simply retried
    const last = await env.DB.prepare("SELECT MAX(block_end) AS e FROM number_blocks WHERE tenant_id = ?1 AND branch_id = ?2 AND scope = ?3 AND year = ?4").bind(dev.tenant_id, dev.branch_id, scope, year).first();
    const start = (last && last.e ? last.e : 0) + 1, end = start + size - 1;
    try {
      await env.DB.prepare("INSERT INTO number_blocks (tenant_id, branch_id, device_id, scope, year, block_start, block_end) VALUES (?1,?2,?3,?4,?5,?6,?7)").bind(dev.tenant_id, dev.branch_id, dev.device_id, scope, year, start, end).run();
      return json(200, { start, end });
    } catch (error) { /* unique clash: try again */ }
  }
  return json(503, { message: "Could not allocate numbers, try again." });
}
