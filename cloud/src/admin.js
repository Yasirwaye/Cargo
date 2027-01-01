// The owner's dashboard API. Not for shipping companies: it is protected by a secret token that only the platform owner holds.
import { viewerHash } from "./viewer.js";
import { publish, forgetMinimum } from "./releases.js";
import { json, nairobiToday, nowIso, rules, sha256hex } from "./lib.js";

const insertLog = (env, tenantId, branchId, tbl, row) =>
  env.DB.prepare("INSERT INTO change_log (tenant_id, branch_id, tbl, row_id, op, data) VALUES (?1,?2,?3,?4,'upsert',?5)").bind(tenantId, branchId, tbl, row.id, JSON.stringify(row));
const audit = (env, tenantId, action, detail) =>
  env.DB.prepare("INSERT INTO audit_log (id, tenant_id, branch_id, actor_user_id, device_id, action, entity_table, entity_id, detail, at) VALUES (?1,?2,'','owner-dashboard','',?3,'','',?4,?5)")
    .bind(crypto.randomUUID(), tenantId || "platform", action, JSON.stringify(detail), nowIso());

async function isOwner(env, request) {                    // constant-time comparison of the hash of the token
  const given = await sha256hex((request.headers.get("Authorization") || "").replace(/^Bearer /, ""));
  const wanted = env.ADMIN_TOKEN_HASH || "";
  if (given.length !== wanted.length || !wanted) return false;
  let diff = 0;
  for (let i = 0; i < given.length; i++) diff |= given.charCodeAt(i) ^ wanted.charCodeAt(i);
  return diff === 0;
}

const CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
const newCode = () => Array.from({ length: 3 }, () => Array.from(crypto.getRandomValues(new Uint8Array(4)), (b) => CODE_ALPHABET[b % CODE_ALPHABET.length]).join("")).join("-");
const addDays = (date, days) => new Date(Date.parse(date) + days * 86400000).toISOString().slice(0, 10);

export async function admin(env, request, url) {
  if (!(await isOwner(env, request))) return json(401, { message: "Not allowed." });
  const path = url.pathname.replace("/admin/api/", "");
  let body = {};
  if (request.method !== "GET") { try { body = await request.json(); } catch (error) { return json(400, { message: "That request is not valid." }); } }
  const t = body.tenant_id;
  switch (`${request.method} ${path}`) {
    case "POST tenants": {
      if (!body.id || !body.name) return json(400, { message: "A company needs an id and a name." });
      await env.DB.batch([env.DB.prepare("INSERT INTO tenants (id, name, reference_prefix, max_active_branches, max_devices_per_branch, created_at) VALUES (?1,?2,?3,?4,?5,?6)")
        .bind(body.id, body.name, body.reference_prefix || "LBC", body.max_active_branches ?? 1, body.max_devices_per_branch ?? 4, nowIso()), audit(env, body.id, "tenant.create", { name: body.name })]);
      return json(200, { ok: true });
    }
    case "POST tenants/limits": {                          // THE commercial control: a second branch cannot exist until this is raised
      await env.DB.batch([env.DB.prepare("UPDATE tenants SET max_active_branches = COALESCE(?2, max_active_branches), max_devices_per_branch = COALESCE(?3, max_devices_per_branch) WHERE id = ?1")
        .bind(t, body.max_active_branches ?? null, body.max_devices_per_branch ?? null), audit(env, t, "tenant.limits", body)]);
      return json(200, { ok: true });
    }
    case "POST branches": {
      const code = String(body.code || "").toUpperCase();
      if (!/^[A-Z]{2,5}$/.test(code) || !body.name) return json(400, { message: "A branch needs a code of 2 to 5 letters and a name." });
      const tenant = await env.DB.prepare("SELECT * FROM tenants WHERE id = ?1").bind(t).first();
      if (!tenant) return json(404, { message: "Unknown company." });
      const active = await env.DB.prepare("SELECT count(*) AS n FROM branches WHERE tenant_id = ?1 AND status = 'active'").bind(t).first();
      if (active.n >= tenant.max_active_branches) return json(403, { message: `This plan allows ${tenant.max_active_branches} active branch(es). Raise the limit first.` });
      const row = { id: crypto.randomUUID(), tenant_id: t, branch_id: "", code: String(body.code || "").toUpperCase(), name: body.name || "", timezone: body.timezone || "Africa/Nairobi", status: "active", row_rev: 1 };
      row.branch_id = row.id;
      try {
        await env.DB.batch([env.DB.prepare("INSERT INTO branches (id, tenant_id, branch_id, code, name, timezone, status, row_rev) VALUES (?1,?2,?3,?4,?5,?6,?7,?8)")
          .bind(row.id, t, row.id, row.code, row.name, row.timezone, row.status, 1), insertLog(env, t, row.id, "branches", row), audit(env, t, "branch.create", { code: row.code })]);
      } catch (error) { return json(409, { message: "That branch code is already used in this company." }); }
      return json(200, { branch_id: row.id });
    }
    case "POST users": {
      if (!["owner", "manager", "counter", "warehouse", "accountant"].includes(body.role) || !body.name) return json(400, { message: "A user needs a name and a role." });
      const row = { id: body.id || crypto.randomUUID(), tenant_id: t, branch_id: body.branch_id, name: body.name, role: body.role, pin_hash: /^[0-9a-f]{32}\$[0-9a-f]{64}$/.test(body.pin_hash || "") ? body.pin_hash : "", must_change_pin: body.must_change_pin === 0 ? 0 : 1, status: "active", email: String(body.email || "").trim().toLowerCase(), approval: "approved", created_at: nowIso(), row_rev: 1 };
      await env.DB.batch([env.DB.prepare("INSERT INTO users (id, tenant_id, branch_id, name, role, pin_hash, must_change_pin, status, email, approval, created_at, row_rev) VALUES (?1,?2,?3,?4,?5,?8,?9,'active',?7,'approved',?6,1)")
        .bind(row.id, t, row.branch_id, row.name, row.role, row.created_at, row.email, row.pin_hash, row.must_change_pin), insertLog(env, t, row.branch_id, "users", row), audit(env, t, "user.create", { name: row.name, role: row.role })]);
      return json(200, { user_id: row.id });
    }
    case "POST enrolment-codes": {
      const code = newCode();
      const expires = new Date(Date.now() + (body.valid_days ?? 7) * 86400000).toISOString().replace(/\.\d+Z$/, "Z");
      await env.DB.batch([env.DB.prepare("INSERT INTO enrolment_codes (code_hash, tenant_id, branch_id, label, licence_expires_at, expires_at) VALUES (?1,?2,?3,?4,?5,?6)")
        .bind(await sha256hex(code), t, body.branch_id, body.label || "", body.licence_expires_at || addDays(nairobiToday(), 30), expires), audit(env, t, "enrolment.code", { label: body.label || "" })]);
      return json(200, { code, expires_at: expires });       // shown ONCE: only its hash is kept
    }
    case "POST license": {                                  // extend, set a date, lock, unlock, lock level, grace days
      const lic = await env.DB.prepare("SELECT * FROM licenses WHERE device_id = ?1").bind(body.device_id).first();
      if (!lic) return json(404, { message: "Unknown computer." });
      const expires = body.expires_at || (body.extend_days ? addDays(lic.expires_at > nairobiToday() ? lic.expires_at : nairobiToday(), body.extend_days) : lic.expires_at);
      const status = body.status || lic.status;
      await env.DB.batch([env.DB.prepare("UPDATE licenses SET expires_at = ?2, status = ?3, grace_days = ?4, lock_level = ?5, locked_at = ?6 WHERE device_id = ?1")
        .bind(body.device_id, expires, status, body.grace_days ?? lic.grace_days, body.lock_level || lic.lock_level, status === "LOCKED" ? (lic.status === "LOCKED" && lic.locked_at ? lic.locked_at : nowIso()) : null), audit(env, t, "licence.change", body)]);
      return json(200, { expires_at: expires });
    }
    case "POST license/company": {                         // the same change for every computer of a company: the trial end date, a lock, the lock level, grace days
      const devices = (await env.DB.prepare("SELECT l.* FROM licenses l JOIN devices d ON d.device_id = l.device_id WHERE d.tenant_id = ?1 AND d.status = 'ACTIVE'").bind(t).all()).results;
      if (!devices.length) return json(404, { message: "This company has no computers yet." });
      const statements = devices.map((lic) => {
        const expires = body.expires_at || (body.extend_days ? addDays(lic.expires_at > nairobiToday() ? lic.expires_at : nairobiToday(), body.extend_days) : lic.expires_at);
        const status = body.status || lic.status;
        return env.DB.prepare("UPDATE licenses SET expires_at = ?2, status = ?3, grace_days = ?4, lock_level = ?5, locked_at = ?6 WHERE device_id = ?1")
          .bind(lic.device_id, expires, status, body.grace_days ?? lic.grace_days, body.lock_level || lic.lock_level, status === "LOCKED" ? (lic.status === "LOCKED" && lic.locked_at ? lic.locked_at : nowIso()) : null);
      });
      await env.DB.batch([...statements, audit(env, t, "licence.company", body)]);
      return json(200, { computers: devices.length });
    }
    case "POST tenants/features": {                        // switches: the phone viewer and the reports can be turned off per company
      const allowed = ["viewer", "reports"];
      const features = Object.fromEntries(Object.entries(body.features || {}).filter(([k, v]) => allowed.includes(k) && typeof v === "boolean"));
      const tenant = await env.DB.prepare("SELECT features FROM tenants WHERE id = ?1").bind(t).first();
      if (!tenant) return json(404, { message: "Unknown company." });
      const next = { ...JSON.parse(tenant.features || "{}"), ...features };
      await env.DB.batch([env.DB.prepare("UPDATE tenants SET features = ?2 WHERE id = ?1").bind(t, JSON.stringify(next)), audit(env, t, "tenant.features", features)]);
      return json(200, { features: next });
    }
    case "POST tenants/note":
      await env.DB.batch([env.DB.prepare("UPDATE tenants SET note = ?2 WHERE id = ?1").bind(t, String(body.note || "").slice(0, 500)), audit(env, t, "tenant.note", {})]);
      return json(200, { ok: true });
    case "POST releases": {                                // a release that was signed on the owner's computer (tools/release.py)
      try { const data = await publish(env, body.token); await env.DB.batch([audit(env, null, "release.publish", { version: data.version, minimum: data.minimum_version })]); return json(200, { version: data.version, minimum_version: data.minimum_version }); }
      catch (error) { return json(400, { message: error.message }); }
    }
    case "POST recovery/open": {                           // disaster recovery: for a while, computers may re-send rows the restored server lost
      const hours = Math.min(Number(body.hours || 72), 168);
      await env.DB.batch([env.DB.prepare("INSERT OR REPLACE INTO platform_settings (key, value) VALUES ('reseed_until', ?1)").bind(new Date(Date.now() + hours * 3600000).toISOString().replace(/\.\d+Z$/, "Z")), audit(env, null, "recovery.open", { hours })]);
      return json(200, { hours });
    }
    case "POST recovery/close":
      await env.DB.batch([env.DB.prepare("DELETE FROM platform_settings WHERE key = 'reseed_until'"), audit(env, null, "recovery.close", {})]);
      return json(200, { ok: true });
    case "POST releases/minimum": {
      if (!/^\d+(\.\d+){1,3}$/.test(body.version || "")) return json(400, { message: "Write a version like 0.2.0." });
      await env.DB.batch([env.DB.prepare("INSERT OR REPLACE INTO platform_settings (key, value) VALUES ('minimum_version', ?1)").bind(body.version), audit(env, null, "release.minimum", { version: body.version })]);
      forgetMinimum();
      return json(200, { minimum_version: body.version });
    }
    case "GET releases": {
      const [list, setting] = await env.DB.batch([env.DB.prepare("SELECT id, version, minimum_version, published_at FROM releases ORDER BY published_at DESC"), env.DB.prepare("SELECT value FROM platform_settings WHERE key = 'minimum_version'")]);
      return json(200, { releases: list.results, minimum_version: setting.results[0]?.value || null });
    }
    case "GET backup": {                                   // a logical copy of the whole database, a page at a time (the dashboard and tools/d1_backup.py assemble the file)
      const table = url.searchParams.get("table");
      if (!table) {
        const { results } = await env.DB.prepare("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE '\\_%' ESCAPE '\\' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'd1_%' AND name NOT LIKE '_cf_%' ORDER BY name").all();
        return json(200, { tables: results.map((r) => r.name) });
      }
      if (!/^[a-z_]+$/.test(table)) return json(400, { message: "Bad table." });
      const after = Number(url.searchParams.get("after") || 0);
      const columns = table === "attachment_files" ? "id, tenant_id, branch_id, mime, sha256, length(data) AS bytes" : "*";       // the file bytes stay on the computers and the server; photos are re-sent from the computers after a restore
      const { results } = await env.DB.prepare(`SELECT rowid AS _rowid, ${columns} FROM ${table} WHERE rowid > ?1 ORDER BY rowid LIMIT 200`).bind(after).all();
      return json(200, { rows: results, next: results.length === 200 ? results[results.length - 1]._rowid : null });
    }
    case "POST devices/revoke":
      await env.DB.batch([env.DB.prepare("UPDATE devices SET status = 'REVOKED' WHERE device_id = ?1").bind(body.device_id), audit(env, t, "device.revoke", body)]);
      return json(200, { ok: true });
    case "POST reset-pin": {                                // clears the PIN; every PC receives the change and asks for a new one
      const user = await env.DB.prepare("SELECT * FROM users WHERE id = ?1 AND tenant_id = ?2").bind(body.user_id, t).first();
      if (!user) return json(404, { message: "Unknown user." });
      const fresh = /^[0-9a-f]{32}\$[0-9a-f]{64}$/.test(body.pin_hash || "") ? body.pin_hash : "";     // a temporary password, already hashed in the browser
      const mustChange = body.must_change === false ? 0 : 1;                   // a password chosen for someone is temporary unless you say otherwise
      const next = { ...user, pin_hash: fresh, must_change_pin: mustChange, row_rev: user.row_rev + 1 };
      await env.DB.batch([env.DB.prepare("UPDATE users SET pin_hash = ?3, must_change_pin = ?4, row_rev = ?2 WHERE id = ?1").bind(user.id, next.row_rev, fresh, mustChange), insertLog(env, t, user.branch_id, "users", next),
        audit(env, t, "pin.reset", { user: user.id, name: user.name })]);
      return json(200, { ok: true });
    }
    case "POST viewers": {
      await env.DB.batch([env.DB.prepare("INSERT OR REPLACE INTO viewers (id, tenant_id, branch_id, name, pin_hash, status, failed_attempts, locked_until) VALUES (?1,?2,?3,?4,?5,'ACTIVE',0,NULL)")
        .bind(body.id, t, body.branch_id, body.name, await viewerHash(env, body.id, body.pin)), audit(env, t, "viewer.create", { id: body.id })]);
      return json(200, { ok: true });
    }
    case "POST viewers/status":
      await env.DB.batch([env.DB.prepare("UPDATE viewers SET status = ?2 WHERE id = ?1").bind(body.id, body.status), audit(env, t, "viewer.status", body)]);
      return json(200, { ok: true });
    case "GET overview": {
      const [tenants, branches, devices, users, viewers] = await env.DB.batch([
        env.DB.prepare("SELECT id, name, reference_prefix, status, max_active_branches, max_devices_per_branch, created_at, features, note FROM tenants ORDER BY name"), env.DB.prepare("SELECT id, tenant_id, code, name, status FROM branches ORDER BY code"),
        env.DB.prepare("SELECT d.device_id, d.tenant_id, d.branch_id, d.label, d.status, d.app_version, d.last_sync_at, l.status AS lic_status, l.expires_at, l.grace_days, l.lock_level FROM devices d LEFT JOIN licenses l ON l.device_id = d.device_id ORDER BY d.last_sync_at DESC"),
        env.DB.prepare("SELECT id, tenant_id, branch_id, name, role, status, email, approval, pin_hash = '' AS no_pin FROM users ORDER BY name"), env.DB.prepare("SELECT id, tenant_id, branch_id, name, status FROM viewers")]);
      return json(200, { tenants: tenants.results, branches: branches.results, devices: devices.results, users: users.results, viewers: viewers.results, today: nairobiToday() });
    }
    case "GET export": {                                    // everything a company owns, whatever its licence state
      const tenant = url.searchParams.get("tenant_id");
      const out = {};
      for (const table of rules.synced_tables) {
        const { results } = await env.DB.prepare(`SELECT * FROM ${table} WHERE tenant_id = ?1`).bind(tenant).all();
        out[table] = table === "users" ? results.map(({ pin_hash, ...rest }) => rest) : results;
      }
      return json(200, out);
    }
    case "GET audit": {
      const prefix = (url.searchParams.get("action") || "").replace(/[^a-z._]/g, "");
      const { results } = await env.DB.prepare("SELECT * FROM audit_log WHERE tenant_id = ?1 AND action LIKE ?2 ORDER BY at DESC LIMIT 200").bind(url.searchParams.get("tenant_id"), `${prefix}%`).all();
      return json(200, { audit: results });
    }
    default: return json(404, { message: "Not found" });
  }
}
