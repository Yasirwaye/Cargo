import rules from "../rules.json";

export { rules };
export const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
export const enc = new TextEncoder();
export const nowIso = () => new Date().toISOString().replace(/\.\d+Z$/, "Z");
export const nairobiToday = () => new Date(Date.now() + 3 * 3600000).toISOString().slice(0, 10);   // the branches are in UTC+3 all year
export const placeholders = (n) => Array.from({ length: n }, () => "?").join(",");
export const b64u = (bytes) => btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
export const toB64 = (bytes) => { let s = ""; for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000)); return btoa(s); };   // plain base64 for large byte arrays
export const fromB64u = (text) => Uint8Array.from(atob(text.replaceAll("-", "+").replaceAll("_", "/")), (c) => c.charCodeAt(0));
export const fromHex = (hex) => Uint8Array.from(hex.match(/../g) || [], (h) => parseInt(h, 16));
export const toHex = (buffer) => [...new Uint8Array(buffer)].map((b) => b.toString(16).padStart(2, "0")).join("");
export const sha256hex = async (data) => toHex(await crypto.subtle.digest("SHA-256", typeof data === "string" ? enc.encode(data) : data));
