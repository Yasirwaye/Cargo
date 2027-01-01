// Program versions. A release is a small description (version, minimum version, download address, SHA-256 of the installer, notes) SIGNED with the owner's key on the
// owner's own computer. The Worker only stores it after checking the signature; every PC checks it again before it believes it. The installer file itself is hosted elsewhere.
import { fromB64u, fromHex, json, nowIso, enc } from "./lib.js";

const asNumbers = (v) => String(v).split(".").map((x) => parseInt(x, 10) || 0);
export function olderThan(a, b) {          // is version a older than b?
  const x = asNumbers(a), y = asNumbers(b);
  for (let i = 0; i < Math.max(x.length, y.length); i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) < (y[i] || 0);
  return false;
}

export async function readRelease(env, token) {
  const [kind, body, signature] = String(token || "").replace(/\s/g, "").split(".");
  if (kind !== "LBR1" || !body || !signature) throw new Error("That is not a signed release.");
  const key = await crypto.subtle.importKey("raw", fromHex(env.LICENSE_PUBLIC_KEY), { name: "Ed25519" }, false, ["verify"]);
  if (!(await crypto.subtle.verify({ name: "Ed25519" }, key, fromB64u(signature), enc.encode(body)))) throw new Error("The signature is not valid. The release was not signed with your key.");
  const data = JSON.parse(new TextDecoder().decode(fromB64u(body)));
  if (!/^\d+(\.\d+){1,3}$/.test(data.version || "") || !/^\d+(\.\d+){1,3}$/.test(data.minimum_version || "")) throw new Error("The release has no proper version number.");
  if (!/^https:\/\//.test(data.url || "") || !/^[0-9a-f]{64}$/.test(data.sha256 || "")) throw new Error("A release needs an https download address and the installer's SHA-256.");
  return data;
}

let cached = { at: 0, value: "0.0.0" };
export async function minimumVersion(env) {                  // asked on every push, so remembered for a minute
  if (Date.now() - cached.at < 60000) return cached.value;
  const [setting, latest] = await env.DB.batch([env.DB.prepare("SELECT value FROM platform_settings WHERE key = 'minimum_version'"), env.DB.prepare("SELECT minimum_version FROM releases ORDER BY published_at DESC, rowid DESC LIMIT 1")]);
  cached = { at: Date.now(), value: setting.results[0]?.value || latest.results[0]?.minimum_version || env.MIN_VERSION || "0.0.0" };
  return cached.value;
}
export const forgetMinimum = () => { cached = { at: 0, value: "0.0.0" }; };

// The server's "epoch": a label that changes whenever the database is rebuilt from a backup, so every PC knows to fetch everything again.
export async function recoveryState(env) {
  const { results } = await env.DB.prepare("SELECT key, value FROM platform_settings WHERE key IN ('epoch', 'reseed_until')").all();
  const map = Object.fromEntries(results.map((r) => [r.key, r.value]));
  return { epoch: map.epoch || "1", reseed_until: map.reseed_until || null, reseed_open: Boolean(map.reseed_until && map.reseed_until > nowIso()) };
}

export async function versionAnswer(env) {
  const latest = await env.DB.prepare("SELECT version, token FROM releases ORDER BY published_at DESC, rowid DESC LIMIT 1").first();
  return json(200, { latest: latest?.version || env.LATEST_VERSION || "0.1.0", minimum: await minimumVersion(env), release: latest?.token || null });
}

export async function publish(env, token) {
  const data = await readRelease(env, token);
  const { results } = await env.DB.prepare("SELECT version FROM releases WHERE version = ?1").bind(data.version).all();
  if (results.length) throw new Error(`Version ${data.version} was already published.`);
  await env.DB.prepare("INSERT INTO releases (id, version, minimum_version, token, published_at) VALUES (?1,?2,?3,?4,?5)").bind(crypto.randomUUID(), data.version, data.minimum_version, token.replace(/\s/g, ""), nowIso()).run();
  forgetMinimum();
  return data;
}
