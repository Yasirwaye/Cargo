// Sync: push (changes from a PC), pull (changes from the others), number blocks.
//
// Design rule learned in Phase 0: the database is about 300 ms away from Nairobi, and a free Worker may make only 50 calls.
// So a push is: ONE batch of reads  ->  every change decided IN MEMORY  ->  ONE batch of writes.
import { isLocked, lockMoment } from "./auth.js";
import { json, nowIso, placeholders, rules, sha256hex, toB64 } from "./lib.js";
import { recoveryState } from "./releases.js";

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
  const userIds = ids((m) => [m.user_id, ["user.upsert", "user.set_pin", "user.register"].includes(m.op) ? m.id : null]);
  const emails = ids((m) => (["user.upsert", "user.register"].includes(m.op) && m.data?.email ? String(m.data.email).trim().toLowerCase() : null));
  const customerIds = ids((m) => (m.op === "customer.upsert" ? m.id : null));
  const shipmentIds = ids((m) => (["shipment.update", "shipment.lock"].includes(m.op) ? m.id
    : ["package.upsert", "charge.add", "payment.add", "event.add", "review.resolve", "manifest.add", "manifest.remove", "delivery.confirm", "invoice.issue", "attachment.add"].includes(m.op) ? m.data?.shipment_id
    : ["manifest.seal", "manifest.dispatch", "manifest.reopen"].includes(m.op) ? m.data?.shipment_ids : null));
  const refs = ids((m) => (m.op === "shipment.create" ? m.data?.ref : null));
  const manifestIds = ids((m) => (["manifest.create", "manifest.seal", "manifest.dispatch", "manifest.cancel", "manifest.reopen"].includes(m.op) ? m.id : ["manifest.add", "manifest.remove"].includes(m.op) ? m.data?.manifest_id : null));
  const manifestNos = ids((m) => (m.op === "manifest.create" ? m.data?.manifest_no : null));
  const refItemIds = ids((m) => (m.op === "reference.upsert" ? m.id : null));
  const closeDates = ids((m) => (m.op === "day.close" ? m.data?.business_date : null)).filter((d) => /^\d{4}-\d{2}-\d{2}$/.test(d));
  const restoreTables = ids((m) => (m.op === "row.restore" ? m.data?.table : null)).filter((x) => rules.synced_tables.includes(x));
  const invoiceIds = ids((m) => (["invoice.issue", "invoice.void"].includes(m.op) ? m.id : null));
  const invoiceNos = ids((m) => (m.op === "invoice.issue" ? m.data?.invoice_no : null));
  const attachmentIds = ids((m) => (m.op === "attachment.add" ? m.id : null));
  const branchOps = list.some((m) => m.op === "branch.update");
  const ownerCheck = list.some((m) => m.op === "user.upsert" || m.op === "user.register");
  const closingIds = ids((m) => (m.op === "day.approve" ? m.id : null));
  const refItemKeys = ids((m) => (m.op === "reference.upsert" ? `${m.data?.list_name}/${String(m.data?.code ?? "").trim()}` : null));
  const packageIds = ids((m) => (m.op === "package.upsert" ? m.id : null));
  const reversedIds = ids((m) => (m.op === "payment.add" ? m.data?.reverses_payment_id : m.op === "cash.exchange" ? m.data?.payment_id : null));
  const none = env.DB.prepare("SELECT 1 WHERE 0");
  const t = dev.tenant_id, b = dev.branch_id;          // every lookup is limited to THIS branch: a computer of another branch of the same company must not see or touch it
  const reviewIds = ids((m) => (m.op === "review.resolve" ? m.id : null));
  const ENTITY_TABLES = ["shipments", "shipment_packages", "customers", "shipment_events", "payments"];
  const entityAsks = list.filter((m) => m.op === "review.resolve" && ENTITY_TABLES.includes(m.data?.entity_table) && m.data?.entity_id)
    .map((m) => [m.data.entity_table, m.data.entity_id]);
  const entityQueries = entityAsks.map(([table, id]) => env.DB.prepare(`SELECT * FROM ${table} WHERE id = ? AND tenant_id = ? AND branch_id = ?`).bind(id, t, b));
  const [seen, users, customers, shipments, packages, blocks, recentPayments, reversed, reviews, manifestRows, itemRows, refRows, closingRows, branchRows, ownerRows, recoveryRows, invoiceRows, fileRows, attachmentCountRows, billedRows, emailRows, ...rest] = await env.DB.batch([
    mutationIds.length ? env.DB.prepare(`SELECT mutation_id, result FROM mutations WHERE mutation_id IN (${placeholders(mutationIds.length)})`).bind(...mutationIds) : none,
    userIds.length ? env.DB.prepare(`SELECT * FROM users WHERE tenant_id = ? AND id IN (${placeholders(userIds.length)})`).bind(t, ...userIds) : none,
    customerIds.length ? env.DB.prepare(`SELECT * FROM customers WHERE tenant_id = ? AND branch_id = ? AND id IN (${placeholders(customerIds.length)})`).bind(t, b, ...customerIds) : none,
    shipmentIds.length + refs.length ? env.DB.prepare(`SELECT * FROM shipments WHERE tenant_id = ? AND (id IN (${placeholders(shipmentIds.length || 1)}) OR ref IN (${placeholders(refs.length || 1)}))`)
      .bind(t, ...(shipmentIds.length ? shipmentIds : ["-"]), ...(refs.length ? refs : ["-"])) : none,
    packageIds.length + shipmentIds.length ? env.DB.prepare(`SELECT * FROM shipment_packages WHERE tenant_id = ? AND branch_id = ? AND (id IN (${placeholders(packageIds.length || 1)}) OR shipment_id IN (${placeholders(shipmentIds.length || 1)}))`)
      .bind(t, b, ...(packageIds.length ? packageIds : ["-"]), ...(shipmentIds.length ? shipmentIds : ["-"])) : none,
    refs.length + manifestNos.length + invoiceNos.length ? env.DB.prepare("SELECT scope, year, block_start, block_end FROM number_blocks WHERE scope IN ('shipment', 'manifest', 'invoice') AND (device_id = ?1 OR device_id IN (SELECT device_id FROM devices WHERE tenant_id = ?2 AND branch_id = ?3 AND status = 'REVOKED'))")
      .bind(dev.device_id, dev.tenant_id, dev.branch_id) : none,
    shipmentIds.length ? env.DB.prepare(`SELECT shipment_id, amount_minor, currency, method FROM payments WHERE tenant_id = ? AND branch_id = ? AND shipment_id IN (${placeholders(shipmentIds.length)}) AND entry_type = 'payment' AND created_at >= ?`)
      .bind(t, b, ...shipmentIds, new Date(Date.now() - rules.duplicate_payment_minutes * 60000).toISOString()) : none,
    reversedIds.length ? env.DB.prepare(`SELECT p.id, p.shipment_id, p.amount_minor, p.currency, p.entry_type, (SELECT count(*) FROM payments r WHERE r.reverses_payment_id = p.id) AS reversals, COALESCE(p.amount_in_shipment_ccy_minor, p.amount_minor) AS converted, (SELECT COALESCE(SUM(c.applied_in_shipment_ccy_minor), 0) FROM cash_exchanges c WHERE c.payment_id = p.id AND c.kind = 'change_given') AS changed FROM payments p WHERE p.tenant_id = ? AND p.branch_id = ? AND p.id IN (${placeholders(reversedIds.length)})`)
      .bind(t, b, ...reversedIds) : none,
    reviewIds.length ? env.DB.prepare(`SELECT * FROM review_items WHERE tenant_id = ? AND branch_id = ? AND id IN (${placeholders(reviewIds.length)})`).bind(t, b, ...reviewIds) : none,
    manifestIds.length + manifestNos.length ? env.DB.prepare(`SELECT * FROM manifests WHERE tenant_id = ? AND branch_id = ? AND (id IN (${placeholders(manifestIds.length || 1)}) OR manifest_no IN (${placeholders(manifestNos.length || 1)}))`)
      .bind(t, b, ...(manifestIds.length ? manifestIds : ["-"]), ...(manifestNos.length ? manifestNos : ["-"])) : none,
    manifestIds.length + shipmentIds.length ? env.DB.prepare(`SELECT * FROM manifest_items WHERE tenant_id = ? AND branch_id = ? AND (manifest_id IN (${placeholders(manifestIds.length || 1)}) OR shipment_id IN (${placeholders(shipmentIds.length || 1)}))`)
      .bind(t, b, ...(manifestIds.length ? manifestIds : ["-"]), ...(shipmentIds.length ? shipmentIds : ["-"])) : none,
    refItemIds.length ? env.DB.prepare(`SELECT * FROM reference_items WHERE tenant_id = ? AND (id IN (${placeholders(refItemIds.length)}) OR list_name || '/' || code IN (${placeholders(refItemKeys.length)}))`).bind(t, ...refItemIds, ...refItemKeys) : none,
    closeDates.length + closingIds.length ? env.DB.prepare(`SELECT * FROM day_closings WHERE tenant_id = ? AND branch_id = ? AND (business_date IN (${placeholders(closeDates.length || 1)}) OR id IN (${placeholders(closingIds.length || 1)}))`)
      .bind(t, dev.branch_id, ...(closeDates.length ? closeDates : ["-"]), ...(closingIds.length ? closingIds : ["-"])) : none,
    branchOps ? env.DB.prepare("SELECT * FROM branches WHERE tenant_id = ? AND id = ?").bind(t, dev.branch_id) : none,
    ownerCheck ? env.DB.prepare("SELECT count(*) AS n, COALESCE(SUM(CASE WHEN email <> '' AND pin_hash <> '' THEN 1 ELSE 0 END), 0) AS n_login FROM users WHERE tenant_id = ? AND role = 'owner' AND status = 'active'").bind(t) : none,
    restoreTables.length ? env.DB.prepare("SELECT key, value FROM platform_settings WHERE key = 'reseed_until'") : none,
    invoiceIds.length + shipmentIds.length + invoiceNos.length ? env.DB.prepare(`SELECT * FROM invoices WHERE tenant_id = ? AND (id IN (${placeholders(invoiceIds.length || 1)}) OR shipment_id IN (${placeholders(shipmentIds.length || 1)}) OR invoice_no IN (${placeholders(invoiceNos.length || 1)}))`)
      .bind(t, ...(invoiceIds.length ? invoiceIds : ["-"]), ...(shipmentIds.length ? shipmentIds : ["-"]), ...(invoiceNos.length ? invoiceNos : ["-"])) : none,
    attachmentIds.length ? env.DB.prepare(`SELECT id, length(data) AS n, mime, sha256 FROM attachment_files WHERE tenant_id = ? AND branch_id = ? AND id IN (${placeholders(attachmentIds.length)})`).bind(t, b, ...attachmentIds) : none,
    attachmentIds.length ? env.DB.prepare(`SELECT shipment_id, count(*) AS n FROM attachments WHERE tenant_id = ? AND shipment_id IN (${placeholders(shipmentIds.length || 1)}) GROUP BY shipment_id`).bind(t, ...(shipmentIds.length ? shipmentIds : ["-"])) : none,
    invoiceNos.length ? env.DB.prepare(`SELECT shipment_id, SUM(amount_minor) AS billed FROM shipment_charges WHERE tenant_id = ? AND branch_id = ? AND shipment_id IN (${placeholders(shipmentIds.length || 1)}) GROUP BY shipment_id`).bind(t, b, ...(shipmentIds.length ? shipmentIds : ["-"])) : none,
    emails.length ? env.DB.prepare(`SELECT id, lower(email) AS email FROM users WHERE tenant_id = ? AND lower(email) IN (${placeholders(emails.length)})`).bind(t, ...emails) : none,
    ...entityQueries,
    ...closeDates.map((date) => expectedCashQuery(env, dev, date)),
    ...restoreTables.map((tb) => env.DB.prepare(`SELECT name FROM pragma_table_info('${tb}')`)),
  ]);
  const columnRows = rest.slice(entityQueries.length + closeDates.length);
  const entityRows = rest.slice(0, entityQueries.length);
  const reseedUntil = recoveryRows.results[0]?.value || null;
  const expected = new Map(closeDates.map((date, i) => [date, rest[entityQueries.length + i].results]));
  const foreign = new Set(shipments.results.filter((r) => r.branch_id !== b).map((r) => r.id));   // found by id or reference, but they belong to another branch
  shipments.results = shipments.results.filter((r) => r.branch_id === b || !foreign.has(r.id));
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
    manifests: new Map(manifestRows.results.map((r) => [r.id, r])),
    manifestNos: new Set(manifestRows.results.map((r) => r.manifest_no)),
    manifestItems: new Map(itemRows.results.map((r) => [r.id, r])),
    closings: new Map(closingRows.results.map((r) => [r.id, r])),
    branch: branchRows.results[0] || null,
    invoices: new Map(invoiceRows.results.filter((r) => r.branch_id === b).map((r) => [r.id, r])),
    invoiceNos: new Set(invoiceRows.results.map((r) => r.invoice_no)),
    billed: new Map(billedRows.results.map((r) => [r.shipment_id, r.billed])),
    files: new Map(fileRows.results.map((r) => [r.id, r])),
    attachmentCounts: new Map(attachmentCountRows.results.map((r) => [r.shipment_id, r.n])),
    recovery: { reseed_open: Boolean(reseedUntil && reseedUntil > nowIso()) },
    tableColumns: new Map(restoreTables.map((tb, i) => [tb, columnRows[i].results.map((r) => r.name)])),
    owners: ownerRows.results[0]?.n ?? 0,
    loginOwners: ownerRows.results[0]?.n_login ?? 0,
    emails: new Map(emailRows.results.map((r) => [r.email, r.id])),
    expected,
    refItems: new Map(refRows.results.map((r) => [r.id, r])),
    refKeys: new Map(refRows.results.map((r) => [`${r.list_name}/${r.code}`, r])),
    entities: new Map(entityAsks.map(([table, id], i) => [`${table}:${id}`, entityRows[i].results[0]]).filter(([, row]) => row)),
  };
}

// The cash that should be in the drawer for one business day (East Africa time, UTC+3), per currency, worked out by the server from its own records.
const dayRange = (date) => [new Date(`${date}T00:00:00+03:00`).toISOString().replace(".000Z", "Z"), new Date(new Date(`${date}T00:00:00+03:00`).getTime() + 86400000).toISOString().replace(".000Z", "Z")];
function expectedCashQuery(env, dev, date) {
  const [from, to] = dayRange(date);
  const scope = "tenant_id = ?1 AND branch_id = ?2 AND created_at >= ?3 AND created_at < ?4";
  return env.DB.prepare(`SELECT currency, k, SUM(v) AS minor FROM (
      SELECT currency, 'cash_received' AS k, amount_minor AS v FROM payments WHERE ${scope} AND method = 'cash' AND entry_type = 'payment'
      UNION ALL SELECT currency, 'cash_reversed', amount_minor FROM payments WHERE ${scope} AND method = 'cash' AND entry_type = 'reversal'
      UNION ALL SELECT to_currency, 'change_given', to_amount_minor FROM cash_exchanges WHERE ${scope} AND kind = 'change_given'
      UNION ALL SELECT from_currency, 'swap_in', from_amount_minor FROM cash_exchanges WHERE ${scope} AND kind = 'currency_swap'
      UNION ALL SELECT to_currency, 'swap_out', to_amount_minor FROM cash_exchanges WHERE ${scope} AND kind = 'currency_swap') GROUP BY currency, k`).bind(dev.tenant_id, dev.branch_id, from, to);
}
const cashDetail = (rows, currency) => {
  const d = { cash_received: 0, cash_reversed: 0, change_given: 0, swap_in: 0, swap_out: 0 };
  for (const r of rows) if (r.currency === currency) d[r.k] = r.minor;
  return { ...d, expected: d.cash_received - d.cash_reversed - d.change_given + d.swap_in - d.swap_out };
};
const eastAfricaToday = () => new Date(Date.now() + 3 * 3600000).toISOString().slice(0, 10);

// A shipment on a manifest, or handed to the carrier, cannot have its carrier, tracking, weight or size changed until a manager unlocks it.
const frozen = (ship) => Boolean(ship.locked_at) || ship.derived_status === "MANIFESTED";
const FROZEN = "This shipment is locked because it is on a manifest or was handed to the carrier. A manager must unlock it first.";
const activeItems = (ctx, manifestId) => [...ctx.manifestItems.values()].filter((i) => i.manifest_id === manifestId && !i.removed_at);
const sameSet = (list, wanted) => { const a = new Set(list || []); return a.size === wanted.length && wanted.every((x) => a.has(x)); };

// A status change caused by a manifest (the only way to reach MANIFESTED and HANDED_TO_CARRIER): the event and the new status together.
function manifestStep(env, dev, m, ctx, actor, ship, type, eventId, note, extra = {}) {
  const stamp = nowIso();
  const event = { id: eventId, tenant_id: dev.tenant_id, branch_id: dev.branch_id, shipment_id: ship.id, package_id: null, type, validation_state: "accepted",
    actor_user_id: actor.id, device_id: dev.device_id, note, occurred_at: m.device_time || stamp, created_at: stamp };
  const statements = [...insertRow(env, dev, "shipment_events", event), ...guardedUpdate(env, dev, "shipments", ship, { derived_status: type, ...extra })];
  ctx.shipments.set(ship.id, { ...ship, derived_status: type, ...extra, row_rev: ship.row_rev + 1 });
  return statements;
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
    const owned = ctx.blocks.some((b) => b.scope === "shipment" && b.year === Number(match[3]) && b.block_start <= Number(match[4]) && b.block_end >= Number(match[4]));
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
    if (frozen(current) && Object.keys(m.data || {}).some((f) => rules.field_classes.shipments.B.includes(f))) return reject(FROZEN);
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
      if (frozen(ship)) return reject(FROZEN);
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
    const owner = ctx.shipments.get(current.shipment_id);
    if (!owner) return reject("Send the shipment with a package change.");
    if (frozen(owner) && Object.keys(editable).some((f) => rules.field_classes.shipment_packages.B.includes(f))) return reject(FROZEN);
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
    ctx.billed.set(ship.id, (ctx.billed.get(ship.id) ?? 0) + d.amount_minor);       // an invoice later in the same push sees this charge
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
      if (original.changed > 0) return reject("Change was given back on that payment, so it cannot be reversed. Ask a manager to correct it another way.");
      if (!d.reason) return reject("A reversal needs a reason.");
      row.reverses_payment_id = d.reverses_payment_id;
      original.reversals += 1;
      return done(insertRow(env, dev, "payments", row));
    }
    const duplicate = ctx.payments.some((p) => p.shipment_id === row.shipment_id && p.amount_minor === row.amount_minor && p.currency === row.currency && p.method === row.method);
    ctx.payments.push({ shipment_id: row.shipment_id, amount_minor: row.amount_minor, currency: row.currency, method: row.method });
    ctx.reversible.set(row.id, { id: row.id, shipment_id: ship.id, amount_minor: row.amount_minor, currency: row.currency, entry_type: "payment", reversals: 0, converted: row.amount_in_shipment_ccy_minor ?? row.amount_minor, changed: 0 });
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
    if (rules.manual_event_blocked.includes(type)) return reject("That step is recorded by a manifest, not by hand.");
    if (rules.reason_required.includes(type) && !String(m.data.note ?? "").trim()) return reject("This step needs a reason.");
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

  "reference.upsert"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    if (!["carrier", "category", "payment_method", "packaging_type"].includes(d.list_name)) return reject("Unknown list.");
    const code = String(d.code ?? "").trim(), name = String(d.name ?? "").trim(), note = String(d.note ?? "");
    if (!/^[A-Za-z0-9][A-Za-z0-9 ._&\/+()-]{0,39}$/.test(code)) return reject("That name has characters that are not allowed.");
    if (!name || name.length > 60 || note.length > 200) return reject("The name is missing or too long.");
    const other = ctx.refKeys.get(`${d.list_name}/${code}`);
    if (d.only_if_new && (other || ctx.refItems.has(m.id))) return done([]);       // the built-in defaults are only written if nobody has written them yet
    if (other && other.id !== m.id) return reject("That name is already in the list.");
    const current = ctx.refItems.get(m.id);
    const stamp = nowIso();
    const active = d.active === 0 || d.active === false ? 0 : 1;
    if (!current) {
      const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, list_name: d.list_name, code, name, note, active, updated_by: actor.id, updated_at: stamp, row_rev: 1 };
      ctx.refItems.set(row.id, row);
      ctx.refKeys.set(`${d.list_name}/${code}`, row);
      return done(insertRow(env, dev, "reference_items", row));
    }
    const changes = { name, note, active, updated_by: actor.id, updated_at: stamp };
    ctx.refItems.set(current.id, { ...current, ...changes, row_rev: current.row_rev + 1 });
    return done(guardedUpdate(env, dev, "reference_items", current, changes));
  },

  "cash.exchange"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const whole = (n) => Number.isInteger(n) && n > 0;
    if (!rules.currencies.includes(d.from_currency) || !rules.currencies.includes(d.to_currency)) return reject("Unknown currency.");
    if (!whole(d.from_amount_minor) || !whole(d.to_amount_minor)) return reject("Amounts must be whole numbers above zero.");
    const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, kind: d.kind, payment_id: null, shipment_id: null, from_currency: d.from_currency, from_amount_minor: d.from_amount_minor,
      to_currency: d.to_currency, to_amount_minor: d.to_amount_minor, rate: d.rate ?? null, applied_in_shipment_ccy_minor: null, note: String(d.note ?? ""), performed_by: actor.id, created_at: nowIso() };
    if (d.kind === "currency_swap") {
      if (!rules.swap_roles.includes(actor.role)) return reject("Only a manager or accountant can record a currency swap.");
      if (d.from_currency === d.to_currency) return reject("A swap needs two different currencies.");
      const value = Number(d.rate);
      if (!/^\d{1,5}(\.\d{1,8})?$/.test(String(d.rate ?? "")) || !(value >= 1 && value <= 10000)) return reject("That is not a believable rate.");
      return done(insertRow(env, dev, "cash_exchanges", row));
    }
    if (d.kind !== "change_given") return reject("Unknown kind of cash exchange.");
    const original = ctx.reversible.get(d.payment_id);
    if (!original || original.entry_type !== "payment" || original.shipment_id !== d.shipment_id) return reject("Change must name a payment on the same shipment.");
    if (original.reversals > 0) return reject("That payment was reversed.");
    if (!whole(d.applied_in_shipment_ccy_minor)) return reject("Say how much of the payment the change comes to.");
    if (original.changed + d.applied_in_shipment_ccy_minor > original.converted) return reject("That is more change than the customer paid.");
    original.changed += d.applied_in_shipment_ccy_minor;
    Object.assign(row, { payment_id: d.payment_id, shipment_id: d.shipment_id, applied_in_shipment_ccy_minor: d.applied_in_shipment_ccy_minor });
    return done(insertRow(env, dev, "cash_exchanges", row));
  },

  "shipment.lock"(env, dev, m, ctx, actor) {
    const ship = ctx.shipments.get(m.id);
    if (!ship) return reject("Unknown shipment.");
    const lock = m.data?.locked !== false;
    if (!lock && !String(m.data?.reason ?? "").trim()) return reject("Unlocking needs a reason.");
    if (lock === Boolean(ship.locked_at)) return done([]);
    const changes = { locked_at: lock ? nowIso() : null };
    ctx.shipments.set(ship.id, { ...ship, ...changes, row_rev: ship.row_rev + 1 });
    return done([...guardedUpdate(env, dev, "shipments", ship, changes),
      ...insertRow(env, dev, "audit_log", { id: crypto.randomUUID(), tenant_id: dev.tenant_id, branch_id: dev.branch_id, actor_user_id: actor.id, device_id: dev.device_id,
        action: lock ? "shipment.locked" : "shipment.unlocked", entity_table: "shipments", entity_id: ship.id, detail: JSON.stringify({ reason: String(m.data?.reason ?? "") }), at: nowIso() }).slice(0, 1)]);
  },

  "manifest.create"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const match = REF.exec(d.manifest_no || "");
    if (!match || match[1] !== "MAN") return reject("Bad manifest number.");
    if (!ctx.blocks.some((b) => b.scope === "manifest" && b.year === Number(match[3]) && b.block_start <= Number(match[4]) && b.block_end >= Number(match[4]))) return reject("That number is not from this computer's block.");
    if (ctx.manifestNos.has(d.manifest_no) || ctx.manifests.has(m.id)) return reject("That manifest number is already used.");
    const carrier = String(d.carrier ?? "").trim();
    if (!carrier) return reject("Choose the carrier this manifest is for.");
    const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, manifest_no: d.manifest_no, carrier, notes: String(d.notes ?? ""), status: "draft", created_by: actor.id, created_at: nowIso(),
      sealed_by: null, sealed_at: null, dispatched_by: null, dispatched_at: null, handed_to_name: "", handed_to_ref: "", packages_counted: null, row_rev: 1 };
    ctx.manifests.set(row.id, row);
    ctx.manifestNos.add(row.manifest_no);
    return done(insertRow(env, dev, "manifests", row));
  },

  "manifest.add"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const man = ctx.manifests.get(d.manifest_id);
    if (!man) return reject("Unknown manifest.");
    if (man.status !== "draft") return reject("Parcels can only be added to a draft manifest.");
    const ship = ctx.shipments.get(d.shipment_id);
    if (!ship || ship.voided_at) return reject("Unknown shipment.");
    if (ship.derived_status !== "PACKED") return reject("Only a packed shipment can go on a manifest.");
    if (!ship.carrier || !ship.tracking_no) return reject("Set the carrier and tracking number before putting this on a manifest.");
    if (ship.carrier.toLowerCase() !== man.carrier.toLowerCase()) return reject(`This shipment is with ${ship.carrier}, but the manifest is for ${man.carrier}.`);
    const packages = [...ctx.packages.values()].filter((p) => p.shipment_id === ship.id && !p.voided_at);
    const items = Array.isArray(d.items) ? d.items : [];
    if (!packages.length || !sameSet(items.map((i) => i.package_id), packages.map((p) => p.id)) || items.some((i) => !i.id)) return reject("A shipment goes on a manifest with all of its packages.");
    const all = [...ctx.manifestItems.values()];
    if (packages.some((p) => all.some((i) => i.package_id === p.id && !i.removed_at))) return reject("This shipment is already on a manifest.");
    const onThis = new Set(activeItems(ctx, man.id).map((i) => i.shipment_id));
    if (!onThis.has(ship.id) && onThis.size >= rules.manifest_max_shipments) return reject(`A manifest holds at most ${rules.manifest_max_shipments} shipments.`);
    const stamp = nowIso(), statements = [];
    for (const { id, package_id } of items) {
      const earlier = all.find((i) => i.manifest_id === man.id && i.package_id === package_id);
      if (earlier) {                                        // taken off earlier, now put back: the same row comes back to life
        statements.push(...guardedUpdate(env, dev, "manifest_items", earlier, { removed_at: null, added_at: stamp, added_by: actor.id }));
        ctx.manifestItems.set(earlier.id, { ...earlier, removed_at: null, added_at: stamp, row_rev: earlier.row_rev + 1 });
      } else {
        const row = { id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, manifest_id: man.id, shipment_id: ship.id, package_id, added_by: actor.id, added_at: stamp, removed_at: null, row_rev: 1 };
        ctx.manifestItems.set(id, row);
        statements.push(...insertRow(env, dev, "manifest_items", row));
      }
    }
    return done(statements);
  },

  "manifest.remove"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const man = ctx.manifests.get(d.manifest_id);
    if (!man) return reject("Unknown manifest.");
    if (man.status !== "draft") return reject("Parcels can only be taken off a draft manifest. A manager can re-open a sealed one.");
    const items = activeItems(ctx, man.id).filter((i) => i.shipment_id === d.shipment_id);
    if (!items.length) return done([]);
    const stamp = nowIso(), statements = [];
    for (const item of items) {
      statements.push(...guardedUpdate(env, dev, "manifest_items", item, { removed_at: stamp }));
      ctx.manifestItems.set(item.id, { ...item, removed_at: stamp, row_rev: item.row_rev + 1 });
    }
    return done(statements);
  },

  "manifest.seal"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const man = ctx.manifests.get(m.id);
    if (!man) return reject("Unknown manifest.");
    if (man.status !== "draft") return reject("Only a draft manifest can be sealed.");
    const items = activeItems(ctx, man.id);
    if (!items.length) return reject("A manifest with no parcels cannot be sealed.");
    const shipIds = [...new Set(items.map((i) => i.shipment_id))];
    if (!sameSet(d.shipment_ids, shipIds)) return reject("The manifest changed while you were working. Open it again and retry.");
    const stamp = nowIso(), statements = [];
    for (const id of shipIds) {
      const ship = ctx.shipments.get(id);
      if (!ship || ship.voided_at || ship.derived_status !== "PACKED") return reject(`${ship ? ship.ref : "A shipment"} is no longer packed.`);
      if (!ship.carrier || !ship.tracking_no || ship.carrier.toLowerCase() !== man.carrier.toLowerCase()) return reject(`${ship.ref} needs the manifest's carrier and a tracking number.`);
      const have = new Set(items.filter((i) => i.shipment_id === id).map((i) => i.package_id));
      const need = [...ctx.packages.values()].filter((p) => p.shipment_id === id && !p.voided_at).map((p) => p.id);
      if (!sameSet([...have], need)) return reject(`${ship.ref} has packages that are not on this manifest.`);
      if (!d.event_ids?.[id]) return reject("A step is missing its record number.");
      statements.push(...manifestStep(env, dev, m, ctx, actor, ship, "MANIFESTED", d.event_ids[id], `Sealed on ${man.manifest_no}`));
    }
    statements.push(...guardedUpdate(env, dev, "manifests", man, { status: "sealed", sealed_by: actor.id, sealed_at: stamp }));
    ctx.manifests.set(man.id, { ...man, status: "sealed", row_rev: man.row_rev + 1 });
    return done(statements);
  },

  "manifest.dispatch"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const man = ctx.manifests.get(m.id);
    if (!man) return reject("Unknown manifest.");
    if (man.status !== "sealed") return reject("Only a sealed manifest can be handed over.");
    const items = activeItems(ctx, man.id);
    const shipIds = [...new Set(items.map((i) => i.shipment_id))];
    if (!sameSet(d.shipment_ids, shipIds)) return reject("The manifest changed. Open it again and retry.");
    const who = String(d.handed_to_name ?? "").trim();
    if (!who) return reject("Write down who took the parcels.");
    if (d.packages_counted !== items.length) return reject(`The count does not match: ${items.length} parcels are on this manifest.`);
    if (!d.handover_id) return reject("A step is missing its record number.");
    const stamp = nowIso(), statements = [];
    for (const id of shipIds) {
      const ship = ctx.shipments.get(id);
      if (!ship || ship.derived_status !== "MANIFESTED") return reject(`${ship ? ship.ref : "A shipment"} is not on the sealed manifest any more.`);
      if (!d.event_ids?.[id]) return reject("A step is missing its record number.");
      statements.push(...manifestStep(env, dev, m, ctx, actor, ship, "HANDED_TO_CARRIER", d.event_ids[id], `Handed over on ${man.manifest_no} to ${who}`, { locked_at: stamp }));
    }
    statements.push(...guardedUpdate(env, dev, "manifests", man, { status: "dispatched", dispatched_by: actor.id, dispatched_at: stamp, handed_to_name: who, handed_to_ref: String(d.handed_to_ref ?? "").trim(), packages_counted: items.length }));
    statements.push(...insertRow(env, dev, "handovers", { id: d.handover_id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, manifest_id: man.id, kind: "to_carrier", from_user_id: actor.id,
      to_name: who, to_ref: String(d.handed_to_ref ?? "").trim(), package_count: items.length, handed_at: stamp, created_at: stamp }));
    ctx.manifests.set(man.id, { ...man, status: "dispatched", row_rev: man.row_rev + 1 });
    return done(statements);
  },

  "manifest.cancel"(env, dev, m, ctx, actor) {
    const man = ctx.manifests.get(m.id);
    if (!man) return reject("Unknown manifest.");
    if (man.status !== "draft") return reject("Only a draft manifest can be cancelled.");
    const stamp = nowIso(), statements = [];
    for (const item of activeItems(ctx, man.id)) {
      statements.push(...guardedUpdate(env, dev, "manifest_items", item, { removed_at: stamp }));
      ctx.manifestItems.set(item.id, { ...item, removed_at: stamp, row_rev: item.row_rev + 1 });
    }
    statements.push(...guardedUpdate(env, dev, "manifests", man, { status: "cancelled" }));
    ctx.manifests.set(man.id, { ...man, status: "cancelled", row_rev: man.row_rev + 1 });
    return done(statements);
  },

  "manifest.reopen"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const man = ctx.manifests.get(m.id);
    if (!man) return reject("Unknown manifest.");
    if (man.status !== "sealed") return reject("Only a sealed manifest can be re-opened. Once the parcels are handed over it is final.");
    const shipIds = [...new Set(activeItems(ctx, man.id).map((i) => i.shipment_id))];
    if (!sameSet(d.shipment_ids, shipIds)) return reject("The manifest changed. Open it again and retry.");
    const statements = [];
    for (const id of shipIds) {
      const ship = ctx.shipments.get(id);
      if (!ship || ship.derived_status !== "MANIFESTED") return reject(`${ship ? ship.ref : "A shipment"} is not on the sealed manifest any more.`);
      if (!d.event_ids?.[id]) return reject("A step is missing its record number.");
      statements.push(...manifestStep(env, dev, m, ctx, actor, ship, "PACKED", d.event_ids[id], `${man.manifest_no} was re-opened`));
    }
    statements.push(...guardedUpdate(env, dev, "manifests", man, { status: "draft", sealed_by: null, sealed_at: null }));
    ctx.manifests.set(man.id, { ...man, status: "draft", row_rev: man.row_rev + 1 });
    return done(statements);
  },

  "delivery.confirm"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const ship = ctx.shipments.get(d.shipment_id);
    if (!ship || ship.voided_at) return reject("Unknown shipment.");
    if (!(rules.transitions[ship.derived_status] || []).includes("DELIVERED")) return reject(`A shipment that is ${ship.derived_status} cannot be confirmed as delivered yet.`);
    const who = String(d.receiver_name ?? "").trim();
    if (!who) return reject("Write down who received it.");
    if (!/^\d{4}-\d{2}-\d{2}$/.test(d.delivered_on ?? "") || d.delivered_on > eastAfricaToday()) return reject("The delivery date is missing or in the future.");
    if (!d.event_id) return reject("A step is missing its record number.");
    const statements = manifestStep(env, dev, m, ctx, actor, ship, "DELIVERED", d.event_id, `Received by ${who}`);
    statements.push(...insertRow(env, dev, "delivery_confirmations", { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, shipment_id: ship.id, receiver_name: who,
      delivered_on: d.delivered_on, note: String(d.note ?? "").slice(0, 300), recorded_by: actor.id, created_at: nowIso() }));
    return done(statements);
  },

  "day.close"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    if (!/^\d{4}-\d{2}-\d{2}$/.test(d.business_date ?? "") || d.business_date > eastAfricaToday()) return reject("The day is missing or in the future.");
    const entries = Array.isArray(d.entries) ? d.entries : [];
    if (!entries.length || new Set(entries.map((e) => e.currency)).size !== entries.length) return reject("Count each currency once.");
    const rows = [], stamp = nowIso();
    for (const e of entries) {
      if (!rules.currencies.includes(e.currency) || !Number.isInteger(e.counted_minor) || e.counted_minor < 0 || !e.id) return reject("Each count needs a currency and a whole amount.");
      const earlier = [...ctx.closings.values()].find((c) => c.business_date === d.business_date && c.currency === e.currency && c.status !== "rejected");
      if (earlier) return reject(`${e.currency} for ${d.business_date} is already closed (${earlier.status}).`);
      const detail = cashDetail(ctx.expected.get(d.business_date) || [], e.currency);
      const variance = e.counted_minor - detail.expected;
      const note = String(e.note ?? "").trim();
      if (variance !== 0 && !note) return reject(`${e.currency} is ${variance > 0 ? "over" : "short"}: say why.`);
      const { expected, ...parts } = detail;
      rows.push({ id: e.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, business_date: d.business_date, currency: e.currency, expected_minor: expected, counted_minor: e.counted_minor,
        variance_minor: variance, detail: JSON.stringify(parts), note, status: "pending", closed_by: actor.id, closed_at: stamp, decided_by: null, decided_at: null, decision_note: "", row_rev: 1 });
    }
    const statements = [];
    for (const row of rows) { ctx.closings.set(row.id, row); statements.push(...insertRow(env, dev, "day_closings", row)); }
    return done(statements);
  },

  "day.approve"(env, dev, m, ctx, actor) {
    const c = ctx.closings.get(m.id);
    if (!c) return reject("Unknown closing.");
    if (c.status !== "pending") return reject("This closing was already decided.");
    const decision = m.data?.decision;
    if (!["approve", "reject"].includes(decision)) return reject("Choose approve or reject.");
    if (c.closed_by === actor.id && actor.role !== "owner") return reject("Someone else must approve a count you made yourself.");
    const note = String(m.data?.note ?? "").trim();
    if (decision === "reject" && !note) return reject("Say why the count is rejected.");
    const changes = { status: decision === "approve" ? "approved" : "rejected", decided_by: actor.id, decided_at: nowIso(), decision_note: note };
    ctx.closings.set(c.id, { ...c, ...changes, row_rev: c.row_rev + 1 });
    return done(guardedUpdate(env, dev, "day_closings", c, changes));
  },

  "branch.update"(env, dev, m, ctx, actor) {
    const branch = ctx.branch;
    if (!branch || m.id !== branch.id) return reject("Unknown branch.");
    const limits = { display_name: 80, address: 200, phone: 40, email: 120, footer_text: 300 };
    const changes = {};
    for (const [field, value] of Object.entries(m.data || {})) {
      if (!(field in limits)) return reject(`${field} cannot be changed here.`);
      const text = String(value ?? "").trim();
      if (text.length > limits[field]) return reject(`${field} is too long.`);
      changes[field] = text;
    }
    if (!Object.keys(changes).length) return done([]);
    ctx.branch = { ...branch, ...changes, row_rev: branch.row_rev + 1 };
    return done(guardedUpdate(env, dev, "branches", branch, changes));
  },

  "row.restore"(env, dev, m, ctx, actor) {                 // disaster recovery only: put back a row the restored server lost. Never changes a row that exists.
    const d = m.data || {};
    if (!ctx.recovery.reseed_open) return reject("The server is not accepting re-sent data right now. Ask your supplier to open the recovery window.");
    if (!rules.synced_tables.includes(d.table) || !d.row || typeof d.row !== "object") return reject("Unknown table.");
    const row = d.row, columns = ctx.tableColumns.get(d.table);
    if (!columns || !row.id || row.tenant_id !== dev.tenant_id || row.branch_id !== dev.branch_id) return reject("That row does not belong to this branch.");
    const keys = Object.keys(row);
    if (keys.some((k) => !columns.includes(k))) return reject("That row has columns this server does not know.");
    const table = d.table;
    return done([
      env.DB.prepare(`INSERT INTO ${table} (${keys.join(",")}) SELECT ${placeholders(keys.length)} WHERE NOT EXISTS (SELECT 1 FROM ${table} WHERE id = ?${keys.length + 1})`).bind(...keys.map((k) => row[k]), row.id),
      env.DB.prepare("INSERT INTO change_log (tenant_id, branch_id, tbl, row_id, op, data) SELECT ?1,?2,?3,?4,'upsert',?5 WHERE changes() = 1").bind(dev.tenant_id, dev.branch_id, table, row.id, JSON.stringify(row)),
    ]);
  },

  "invoice.issue"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const ship = ctx.shipments.get(d.shipment_id);
    if (!ship || ship.voided_at) return reject("Unknown shipment.");
    if (ship.derived_status === "CANCELLED") return reject("A cancelled shipment cannot be invoiced.");
    const match = REF.exec(d.invoice_no || "");
    if (!match || match[1] !== "INV") return reject("Bad invoice number.");
    if (!ctx.blocks.some((b) => b.scope === "invoice" && b.year === Number(match[3]) && b.block_start <= Number(match[4]) && b.block_end >= Number(match[4]))) return reject("That number is not from this computer's block.");
    if (ctx.invoices.has(m.id) || ctx.invoiceNos.has(d.invoice_no)) return reject("That invoice number is already used.");
    if ([...ctx.invoices.values()].some((i) => i.shipment_id === ship.id && i.status === "issued")) return reject("This shipment already has an invoice. Void it first to issue another.");
    if (d.currency !== ship.currency) return reject("The invoice must be in the shipment's currency.");
    const lines = Array.isArray(d.lines) ? d.lines : [];
    if (!lines.length || lines.some((l) => !Array.isArray(l) || typeof l[0] !== "string" || !Number.isInteger(l[1]))) return reject("An invoice needs its lines.");
    const total = lines.reduce((n, l) => n + l[1], 0);
    if (total !== d.total_minor || total <= 0) return reject("The invoice total does not add up.");
    if (total !== (ctx.billed.get(ship.id) ?? 0)) return reject("The charges changed since this invoice was made. Make it again.");
    const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, shipment_id: ship.id, invoice_no: d.invoice_no, currency: ship.currency, total_minor: total, lines: JSON.stringify(lines),
      bill_to: JSON.stringify(d.bill_to && typeof d.bill_to === "object" ? d.bill_to : {}).slice(0, 1000), status: "issued", issued_by: actor.id, issued_at: nowIso(), voided_by: null, voided_at: null, void_reason: "", row_rev: 1 };
    ctx.invoices.set(row.id, row);
    ctx.invoiceNos.add(row.invoice_no);
    return done(insertRow(env, dev, "invoices", row));
  },

  "attachment.add"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const ship = ctx.shipments.get(d.shipment_id);
    if (!ship || ship.voided_at) return reject("Unknown shipment.");
    if (!["delivery_photo", "document", "other"].includes(d.kind)) return reject("Unknown kind of attachment.");
    const file = ctx.files.get(m.id);
    if (!file) return reject("The file has not reached the server. It will be sent again.");
    if (file.sha256 !== d.sha256 || file.n !== d.size_bytes || file.mime !== d.mime) return reject("The file does not match its description.");
    const filename = String(d.filename ?? "").replace(/[\\/\u0000-\u001f]/g, "").trim().slice(0, 80);
    if (!filename) return reject("An attachment needs a file name.");
    if ((ctx.attachmentCounts.get(ship.id) ?? 0) >= rules.attachments_per_shipment) return reject(`A shipment can hold at most ${rules.attachments_per_shipment} attachments.`);
    ctx.attachmentCounts.set(ship.id, (ctx.attachmentCounts.get(ship.id) ?? 0) + 1);
    return done(insertRow(env, dev, "attachments", { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, shipment_id: ship.id, kind: d.kind, filename, mime: file.mime, size_bytes: file.n,
      sha256: file.sha256, note: String(d.note ?? "").slice(0, 300), created_by: actor.id, created_at: nowIso(), row_rev: 1 }));
  },

  "invoice.void"(env, dev, m, ctx, actor) {
    const inv = ctx.invoices.get(m.id);
    if (!inv) return reject("Unknown invoice.");
    if (inv.status !== "issued") return reject("This invoice was already voided.");
    const reason = String(m.data?.reason ?? "").trim();
    if (!reason) return reject("Voiding an invoice needs a reason.");
    const changes = { status: "voided", voided_by: actor.id, voided_at: nowIso(), void_reason: reason.slice(0, 300) };
    ctx.invoices.set(inv.id, { ...inv, ...changes, row_rev: inv.row_rev + 1 });
    return done(guardedUpdate(env, dev, "invoices", inv, changes));
  },

  "print.record"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    if (!["label", "master_label", "consignment_note", "receipt", "invoice", "manifest"].includes(d.doc_type)) return reject("Unknown document type.");
    if (!["original", "reprint"].includes(d.kind) || !["printer", "pdf"].includes(d.destination) || !["sent", "failed"].includes(d.status)) return reject("Bad print record.");
    if (d.kind === "reprint" && !String(d.reason ?? "").trim()) return reject("A reprint needs a reason.");
    if (!d.entity_id || typeof d.snapshot !== "string" || d.snapshot.length > 60000) return reject("The print record is missing its content or is too large.");
    if (!Number.isInteger(d.copies) || d.copies < 1 || d.copies > 50) return reject("Bad number of copies.");
    return done(insertRow(env, dev, "print_jobs", { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, doc_type: d.doc_type, entity_id: String(d.entity_id), entity_ref: String(d.entity_ref ?? ""),
      kind: d.kind, reason: String(d.reason ?? ""), copies: d.copies, destination: d.destination, printer_name: String(d.printer_name ?? ""), status: d.status, error: String(d.error ?? "").slice(0, 300),
      snapshot: d.snapshot, printed_by: actor.id, created_at: nowIso() }));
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

  // A person creating their own account on the login page. The server decides: the first owner of a company is active at once; everybody else waits for approval and can
  // never give themselves a role that works before an owner or manager switches them on.
  "user.register"(env, dev, m, ctx) {
    const d = m.data || {};
    const email = String(d.email ?? "").trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email) || email.length > 120) return reject("That email address does not look right.");
    if (ctx.emails.has(email) && ctx.emails.get(email) !== m.id) return reject("There is already an account with that email address.");
    if (ctx.users.has(m.id)) return reject("That account already exists.");
    const name = String(d.name ?? "").trim();
    if (!name || name.length > 80) return reject("A user needs a name.");
    if (!["owner", "manager", "counter", "warehouse", "accountant"].includes(d.role)) return reject("Unknown role.");
    if (typeof d.pin_hash !== "string" || !/^[0-9a-f]{32}\$[0-9a-f]{64}$/.test(d.pin_hash)) return reject("That password is not valid.");
    const first = ctx.loginOwners === 0;          // nobody can sign in as an owner yet (an owner an administrator made without an email does not count): this person is the first
    const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, name, role: first ? "owner" : d.role, pin_hash: d.pin_hash, must_change_pin: 0, status: first ? "active" : "disabled",
      email, approval: first ? "approved" : "pending", created_at: nowIso(), row_rev: 1 };
    ctx.users.set(row.id, row);
    ctx.emails.set(email, row.id);
    if (first) { ctx.owners += 1; ctx.loginOwners += 1; }
    return done(insertRow(env, dev, "users", row));
  },

  "user.upsert"(env, dev, m, ctx, actor) {
    const d = m.data || {};
    const email = d.email === undefined ? "" : String(d.email).trim().toLowerCase();
    if (email && ctx.emails.has(email) && ctx.emails.get(email) !== m.id) return reject("There is already an account with that email address.");
    const current = ctx.users.get(m.id);
    if (d.role === "owner" && actor.role !== "owner") return reject("Only an owner can make an owner.");
    if (current && m.id === actor.id && (("role" in d && d.role !== current.role) || ("status" in d && d.status !== current.status))) return reject("You cannot change your own role or switch yourself off.");
    if (current && current.role === "owner" && current.status === "active" && (("role" in d && d.role !== "owner") || ("status" in d && d.status !== "active"))) {
      if (ctx.owners <= 1) return reject("There must always be one active owner.");
      ctx.owners -= 1;
    }
    if (current && current.role === "owner" && actor.role !== "owner") return reject("Only an owner can change an owner.");
    const fields = {};
    for (const f of ["name", "role", "status", "pin_hash", "must_change_pin", "email", "approval"]) if (f in d) fields[f] = f === "email" ? email : d[f];
    if (fields.approval && !["approved", "pending"].includes(fields.approval)) return reject("Unknown approval state.");
    if (fields.role && !["owner", "manager", "counter", "warehouse", "accountant"].includes(fields.role)) return reject("Unknown role.");
    if (!current) {
      if (!fields.name || !fields.role) return reject("A user needs a name and a role.");
      const row = { id: m.id, tenant_id: dev.tenant_id, branch_id: dev.branch_id, name: "", role: "counter", pin_hash: "", must_change_pin: 0, status: "active", email: "", approval: "approved", created_at: nowIso(), row_rev: 1, ...fields };
      ctx.users.set(row.id, row);
      return done(insertRow(env, dev, "users", row));
    }
    ctx.users.set(current.id, { ...current, ...fields, row_rev: current.row_rev + 1 });
    return done(guardedUpdate(env, dev, "users", current, fields));
  },
};

// The few facts of a change worth keeping in the activity log: never a PIN or a hash, only what a manager would want to read.
const AUDIT_KEYS = ["amount_minor", "currency", "method", "entry_type", "reason", "type", "role", "name", "decision", "locked", "kind", "list_name", "code", "business_date", "usd_in_kes",
  "doc_type", "carrier", "tracking_no", "receiver_name", "handed_to_name", "manifest_no", "status", "from_currency", "to_currency", "to_amount_minor", "from_amount_minor", "shipment_id"];
const auditFacts = (m) => Object.fromEntries(AUDIT_KEYS.filter((k) => m.data && m.data[k] !== undefined && m.data[k] !== null && m.data[k] !== "").map((k) => [k, m.data[k]]));

function plan(env, dev, m, ctx) {
  const allowedRoles = rules.op_roles[m.op];
  if (!allowedRoles) return reject(`Unknown operation ${m.op}.`);
  if (!["print.record", "row.restore"].includes(m.op) && Object.values(m.data || {}).some((v) => typeof v === "string" && v.length > 5000)) return reject("Some text is far too long to be real.");
  if (m.op === "user.register") return planners[m.op](env, dev, m, ctx, null);     // a person with no account yet: the computer is enrolled, that is the proof that counts
  const actor = ctx.users.get(m.user_id);
  if (!actor || actor.tenant_id !== dev.tenant_id || actor.status !== "active") return reject("Unknown or switched-off user.");
  if (actor.branch_id !== dev.branch_id) return reject("This person works at another branch.");
  if (!allowedRoles.includes(actor.role)) return reject("This user's role may not do that.");
  const outcome = planners[m.op](env, dev, m, ctx, actor);
  if (outcome.result.status !== "rejected")           // an audit entry for everything that was accepted in any form
    outcome.statements.push(...insertRow(env, dev, "audit_log", { id: crypto.randomUUID(), tenant_id: dev.tenant_id, branch_id: dev.branch_id, actor_user_id: actor.id, device_id: dev.device_id,
      action: m.op, entity_table: m.table || "", entity_id: m.id, detail: JSON.stringify({ ...auditFacts(m), result: outcome.result.status, mutation: m.mutation_id }), at: nowIso() }).slice(0, 1));
  return outcome;
}

// ---- push ------------------------------------------------------------------------------------------------------
export async function push(env, request, dev, bodyText) {
  const lockedAt = lockMoment(dev);
  if (isLocked(dev) && !lockedAt) return json(403, { locked: true, message: "This computer is locked. Changes stay on the computer and are sent when it is unlocked." });
  let list;
  try { list = JSON.parse(bodyText || "{}").mutations || []; } catch (error) { return json(400, { message: "That request is not valid." }); }
  if (!Array.isArray(list)) return json(400, { message: "That request is not valid." });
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
      if (lockedAt && !(m.device_time && m.device_time < lockedAt)) {          // made after the lock: the program should have been read only, so this is refused (and kept on the computer)
        const result = { status: "rejected", detail: "This was created after the computer was locked for non-payment, so it was not accepted." };
        statements.push(record(m, result));
        results.push({ mutation_id: m.mutation_id, ...result });
        continue;
      }
      const outcome = plan(env, dev, m, ctx);
      if (lockedAt && outcome.result.status !== "rejected" && Date.now() > Date.parse(lockedAt) + rules.late_sync_hours * 3600000)      // allowed, but marked for the owner: it arrived late
        outcome.statements.push(...insertRow(env, dev, "audit_log", { id: crypto.randomUUID(), tenant_id: dev.tenant_id, branch_id: dev.branch_id, actor_user_id: m.user_id ?? null, device_id: dev.device_id,
          action: "late.sync.after.lock", entity_table: m.table || "", entity_id: m.id, detail: JSON.stringify({ op: m.op, created: m.device_time, locked_at: lockedAt }), at: nowIso() }).slice(0, 1));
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
  const wide = rules.tenant_wide_tables;      // lists and rates belong to the whole company, whichever branch saved them
  const { results } = await env.DB.prepare(`SELECT seq, tbl, row_id, op, data FROM change_log WHERE tenant_id = ?1 AND seq > ?3 AND tbl IN (${placeholders(rules.synced_tables.length)}) AND (branch_id = ?2 OR tbl IN (${placeholders(wide.length)})) ORDER BY seq LIMIT 200`)
    .bind(dev.tenant_id, dev.branch_id, since, ...rules.synced_tables, ...wide).all();
  return json(200, { changes: results.map((r) => ({ ...r, data: JSON.parse(r.data) })), more: results.length === 200, server_time: nowIso(), epoch: (await recoveryState(env)).epoch });
}

export async function row(env, url, dev) {             // the server's own copy of one row, for a PC whose change was not applied as it expected
  const table = url.searchParams.get("table"), id = url.searchParams.get("id") || "";
  if (!rules.synced_tables.includes(table)) return json(400, { message: "Unknown table." });
  const where = rules.tenant_wide_tables.includes(table) ? "" : "AND branch_id = ?3";
  const found = await env.DB.prepare(`SELECT * FROM ${table} WHERE id = ?1 AND tenant_id = ?2 ${where}`).bind(...[id, dev.tenant_id, ...(where ? [dev.branch_id] : [])]).first();
  return json(200, { row: found || null });
}

// ---- attachment bytes: their own calls, because they are large compared with a record --------------------------------------------------------------
const sniff = (bytes) => (bytes[0] === 0xff && bytes[1] === 0xd8 ? "image/jpeg" : bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47 ? "image/png"
  : bytes[0] === 0x25 && bytes[1] === 0x50 && bytes[2] === 0x44 && bytes[3] === 0x46 ? "application/pdf" : null);

export async function putFile(env, dev, bodyText) {
  let body;
  try { body = JSON.parse(bodyText); } catch (error) { return json(400, { message: "That request is not valid." }); }
  if (!/^[0-9a-f-]{36}$/.test(body.id || "") || typeof body.data_b64 !== "string") return json(400, { message: "That request is not valid." });
  let bytes;
  try { bytes = Uint8Array.from(atob(body.data_b64), (c) => c.charCodeAt(0)); } catch (error) { return json(400, { message: "That file is not valid." }); }
  if (!bytes.length || bytes.length > rules.attachment_max_bytes) return json(413, { message: "That file is too large." });
  const mime = sniff(bytes);
  if (!mime) return json(400, { message: "Only photos (JPEG, PNG) and PDF files can be attached." });
  const hash = await sha256hex(bytes);
  if (body.sha256 && body.sha256 !== hash) return json(400, { message: "The file was damaged on the way. It will be sent again." });
  const existing = await env.DB.prepare("SELECT tenant_id, branch_id, sha256 FROM attachment_files WHERE id = ?1").bind(body.id).first();
  if (existing) return existing.tenant_id === dev.tenant_id && existing.branch_id === dev.branch_id && existing.sha256 === hash ? json(200, { ok: true, already: true }) : json(409, { message: "That file id is taken." });
  const used = await env.DB.prepare("SELECT COALESCE(SUM(length(data)), 0) AS n FROM attachment_files WHERE tenant_id = ?1").bind(dev.tenant_id).first();
  if (used.n + bytes.length > rules.attachment_tenant_max_bytes) return json(507, { message: "This company has used all its attachment space." });
  await env.DB.prepare("INSERT INTO attachment_files (id, tenant_id, branch_id, data, mime, sha256, uploaded) VALUES (?1,?2,?3,?4,?5,?6,1)").bind(body.id, dev.tenant_id, dev.branch_id, bytes, mime, hash).run();
  return json(200, { ok: true });
}

export async function getFile(env, url, dev) {
  const row = await env.DB.prepare("SELECT data, mime, sha256 FROM attachment_files WHERE id = ?1 AND tenant_id = ?2 AND branch_id = ?3").bind(url.searchParams.get("id") || "", dev.tenant_id, dev.branch_id).first();
  if (!row) return json(404, { message: "Not found" });
  return json(200, { data_b64: toB64(new Uint8Array(row.data)), mime: row.mime, sha256: row.sha256 });
}

export async function devices(env, dev) {             // the computers of this branch and when each last synced
  const { results } = await env.DB.prepare("SELECT device_id, label, app_version, status, created_at, last_sync_at FROM devices WHERE tenant_id = ?1 AND branch_id = ?2 ORDER BY created_at").bind(dev.tenant_id, dev.branch_id).all();
  return json(200, { devices: results.map((d) => ({ ...d, this_computer: d.device_id === dev.device_id })), server_time: nowIso() });
}

export async function audit(env, url, dev) {          // the activity log: who did what, on which computer
  const limit = Math.min(Number(url.searchParams.get("limit") || 200), 500);
  const prefix = (url.searchParams.get("action") || "").replace(/[^a-z._]/g, "");
  const { results } = await env.DB.prepare(`SELECT a.at, a.action, a.entity_table, a.entity_id, a.detail, u.name AS who, u.role, d.label AS computer, a.device_id
    FROM audit_log a LEFT JOIN users u ON u.id = a.actor_user_id LEFT JOIN devices d ON d.device_id = a.device_id
    WHERE a.tenant_id = ?1 AND a.branch_id = ?2 AND a.action LIKE ?3 ORDER BY a.at DESC, a.rowid DESC LIMIT ?4`).bind(dev.tenant_id, dev.branch_id, `${prefix}%`, limit).all();
  return json(200, { entries: results.map((r) => ({ ...r, detail: JSON.parse(r.detail || "{}") })), server_time: nowIso() });
}

export async function blocks(env, dev, bodyText) {
  if (isLocked(dev)) return json(403, { locked: true, message: "This computer is locked." });
  let parsed;
  try { parsed = JSON.parse(bodyText || "{}"); } catch (error) { return json(400, { message: "That request is not valid." }); }
  const { scope = "shipment", year, size = rules.block_size_default } = parsed;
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
