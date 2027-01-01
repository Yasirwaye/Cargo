// Every request from a PC is signed with that PC's own key. Knowing a computer's id is not enough to act as it.
import { enc, fromB64u, fromHex, json, nairobiToday, rules, sha256hex } from "./lib.js";

const cache = new Map();   // device id -> { device, at }. A revoked PC stays accepted for at most DEVICE_CACHE_SECONDS.

async function loadDevice(env, id) {
  const ttl = Number(env.DEVICE_CACHE_SECONDS ?? 30) * 1000;
  const hit = cache.get(id);
  if (hit && Date.now() - hit.at < ttl) return hit.device;
  const device = await env.DB.prepare(
    "SELECT d.*, l.status AS lic_status, l.expires_at, l.grace_days, l.lock_level, l.locked_at FROM devices d LEFT JOIN licenses l ON l.device_id = d.device_id WHERE d.device_id = ?1")
    .bind(id).first();
  if (ttl > 0) cache.set(id, { device, at: Date.now() });
  return device;
}

export const forgetDevice = (id) => cache.delete(id);

export function isLocked(device) {                       // the same rule the app applies on the computer itself
  if (!device || !device.expires_at) return false;
  if (device.lic_status === "LOCKED") return true;
  const last = new Date(Date.parse(device.expires_at) + (device.grace_days || 0) * 86400000).toISOString().slice(0, 10);
  return nairobiToday() > last;
}

// The moment a locked computer stopped being allowed to start new work (null when unknown). Work CREATED before it is still accepted afterwards.
export function lockMoment(device) {
  if (!isLocked(device)) return null;
  if (device.lic_status === "LOCKED") return device.locked_at || null;
  return new Date(Date.parse(device.expires_at) + ((device.grace_days || 0) + 1) * 86400000 - 3 * 3600000).toISOString();     // unpaid: the end of the last grace day, East Africa time
}

// Returns { device } or { response } (a ready answer to send back).
export async function authenticate(env, request, bodyText) {
  const url = new URL(request.url);
  const id = request.headers.get("X-Device-Id") || "";
  const stamp = Number(request.headers.get("X-Timestamp"));
  const signature = request.headers.get("X-Signature") || "";
  if (!id || !signature || !Number.isFinite(stamp)) return { response: json(401, { message: "Unsigned request." }) };
  const skew = Math.abs(Date.now() / 1000 - stamp);
  if (skew > rules.clock_skew_seconds) return { response: json(401, { message: "This computer's clock is wrong. Correct the date and time.", clock: true, server_time: Date.now() / 1000 }) };
  const device = await loadDevice(env, id);
  if (!device || device.status !== "ACTIVE") return { response: json(401, { message: "Unknown or switched-off computer." }) };
  const canonical = `${request.method}\n${url.pathname}${url.search}\n${stamp}\n${await sha256hex(bodyText)}\n${id}`;
  let valid = false;
  try {
    const key = await crypto.subtle.importKey("raw", fromHex(device.public_key), { name: "Ed25519" }, false, ["verify"]);
    valid = await crypto.subtle.verify({ name: "Ed25519" }, key, fromB64u(signature), enc.encode(canonical));
  } catch (error) { valid = false; }
  if (!valid) return { response: json(401, { message: "The signature is not valid." }) };
  return { device };
}
