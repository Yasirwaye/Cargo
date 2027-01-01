import { b64u, enc, json } from "./lib.js";

export async function signMessage(env, prefix, data) {   // Ed25519, same method as Laundry POS
  const pem = env.LICENSE_KEY.replace(/-----[^-]+-----|\s/g, "");
  const key = await crypto.subtle.importKey("pkcs8", Uint8Array.from(atob(pem), (c) => c.charCodeAt(0)), { name: "Ed25519" }, false, ["sign"]);
  const body = b64u(enc.encode(JSON.stringify(data)));
  const signature = new Uint8Array(await crypto.subtle.sign({ name: "Ed25519" }, key, enc.encode(body)));
  return `${prefix}.${body}.${b64u(signature)}`;
}

export async function licenceAnswer(env, device) {
  if (!device.expires_at) return json(404, { message: "No licence for this computer." });
  const tenant = await env.DB.prepare("SELECT features FROM tenants WHERE id = ?1").bind(device.tenant_id).first();
  let features = {};
  try { features = JSON.parse(tenant?.features || "{}"); } catch (e) { features = {}; }
  const answer = { token: await signMessage(env, "LBC1", { machine_id: device.device_id, status: device.lic_status, expires_at: device.expires_at,
    grace_days: device.grace_days, lock_level: device.lock_level, features, issued_at: Date.now() / 1000 }) };
  return json(200, answer);
}
