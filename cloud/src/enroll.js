// A new PC registers with a one-time code from the owner. It sends its PUBLIC key; the private key never leaves the PC.
import { forgetDevice } from "./auth.js";
import { json, nowIso, sha256hex } from "./lib.js";

export async function enroll(env, request) {
  const { code, device_id: deviceId, public_key: publicKey, label = "", app_version: appVersion = "" } = await request.json();
  if (!/^[A-Za-z0-9-]{8,64}$/.test(code || "") || !/^LBC-PC-[0-9A-F]{4}-[0-9A-F]{4}$/.test(deviceId || "") || !/^[0-9a-f]{64}$/.test(publicKey || ""))
    return json(400, { message: "That enrolment request is not valid." });
  const codeHash = await sha256hex(code.toUpperCase());
  const row = await env.DB.prepare("SELECT * FROM enrolment_codes WHERE code_hash = ?1").bind(codeHash).first();
  if (!row || row.used_at || row.expires_at < nowIso()) return json(403, { message: "That code is wrong, already used, or has expired." });
  const tenant = await env.DB.prepare("SELECT * FROM tenants WHERE id = ?1 AND status = 'active'").bind(row.tenant_id).first();
  const branch = await env.DB.prepare("SELECT * FROM branches WHERE id = ?1").bind(row.branch_id).first();
  if (!tenant || !branch) return json(403, { message: "That code no longer belongs to an active branch." });
  // The same computer may be registered again (the app was reinstalled and made a new key) when the owner has issued a new code for the SAME branch.
  const known = await env.DB.prepare("SELECT * FROM devices WHERE device_id = ?1").bind(deviceId).first();
  if (known && (known.tenant_id !== row.tenant_id || known.branch_id !== row.branch_id)) return json(409, { message: "That computer is registered to another branch." });
  const count = await env.DB.prepare("SELECT count(*) AS n FROM devices WHERE tenant_id = ?1 AND branch_id = ?2 AND status = 'ACTIVE' AND device_id != ?3").bind(row.tenant_id, row.branch_id, deviceId).first();
  if (count.n >= tenant.max_devices_per_branch) return json(403, { message: "This branch already has the most computers its plan allows." });
  try {
    await env.DB.batch([
      env.DB.prepare("UPDATE enrolment_codes SET used_at = ?2, used_by_device = ?3 WHERE code_hash = ?1 AND used_at IS NULL").bind(codeHash, nowIso(), deviceId),
      env.DB.prepare("INSERT INTO _guard (ok) VALUES (CASE WHEN changes() = 1 THEN 1 END)"),           // the code was used a moment ago by someone else: cancel everything
      env.DB.prepare("INSERT INTO devices (device_id, tenant_id, branch_id, label, public_key, app_version, created_at) VALUES (?1,?2,?3,?4,?5,?6,?7) "
        + "ON CONFLICT (device_id) DO UPDATE SET public_key = excluded.public_key, status = 'ACTIVE', label = excluded.label, app_version = excluded.app_version")
        .bind(deviceId, row.tenant_id, row.branch_id, label || row.label, publicKey, appVersion, nowIso()),
      env.DB.prepare("INSERT INTO licenses (device_id, expires_at) VALUES (?1, ?2) ON CONFLICT (device_id) DO UPDATE SET expires_at = MAX(licenses.expires_at, excluded.expires_at)").bind(deviceId, row.licence_expires_at),
      env.DB.prepare("DELETE FROM _guard"),
    ]);
    forgetDevice(deviceId);                                  // this server instance must not keep trusting the old key
  } catch (error) { return json(409, { message: "That code or computer could not be registered." }); }
  return json(200, { licence_public_key: env.LICENSE_PUBLIC_KEY || "", support_phone: env.SUPPORT_PHONE || "", tenant: { id: tenant.id, name: tenant.name, reference_prefix: tenant.reference_prefix },
    branch: { id: branch.id, code: branch.code, name: branch.name, timezone: branch.timezone }, licence_expires_at: row.licence_expires_at });
}
