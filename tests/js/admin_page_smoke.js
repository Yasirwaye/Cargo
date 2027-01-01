// Runs the owner console's own script against a tiny fake browser and canned answers: every page, every client tab, and the password form.
const fs = require("fs");
const html = fs.readFileSync(process.argv[2], "utf8");
const script = /<script>([\s\S]*)<\/script>/.exec(html)[1];
class N { constructor(tag) { this.tag = tag; this.kids = []; this.className = ""; this.value = ""; this._text = ""; this.hidden = false; this.style = {}; this.rows = []; }
  append(...k) { this.kids.push(...k); } prepend(...k) { this.kids.unshift(...k); } appendChild(k) { this.kids.push(k); return k; } replaceChildren(...k) { this.kids = k; } remove() {} replaceWith() {} focus() {}
  insertRow() { const r = new N("tr"); this.kids.push(r); return r; } insertCell() { const c = new N("td"); this.kids.push(c); return c; }
  set textContent(v) { this._text = v; this.kids = []; } get textContent() { return this._text + this.kids.map((k) => (k instanceof N ? k.textContent : String(k._data ?? k))).join(" "); } }
const els = {};
const walk = (n, f) => { f(n); for (const k of n.kids || []) if (k instanceof N) walk(k, f); };
global.document = { getElementById: (id) => (els[id] ||= new N("div")), createElement: (t) => new N(t), createTextNode: (s) => ({ _data: s }), body: new N("body"),
  querySelector: (sel) => { let hit = null; walk(els.view || new N("x"), (n) => { if (!hit && n.className === sel.slice(1)) hit = n; }); return hit; } };
global.Node = N;
const store = { lbc_owner_token: "t" };
global.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; }, removeItem: (k) => { delete store[k]; } };
let onHash = () => {}, hash = "#/overview";
global.location = { get hash() { return hash; }, set hash(v) { hash = v; onHash(); }, origin: "https://example.test" };
global.window = { addEventListener: (e, f) => { if (e === "hashchange") onHash = f; } };
global.crypto = require("crypto").webcrypto; global.navigator = { clipboard: { writeText: async () => {} } };
global.confirm = () => true; global.URL = { createObjectURL: () => "blob:x" }; global.Blob = class {};
const today = new Date().toISOString().slice(0, 10), soon = new Date(Date.now() + 3 * 86400000).toISOString().slice(0, 10);
const answers = { overview: { today, tenants: [{ id: "c1", name: "Nairobi Cargo", status: "active", max_active_branches: 1, max_devices_per_branch: 4, features: "{}", note: "" }, { id: "c2", name: "Quiet Ltd", status: "active", max_active_branches: 1, max_devices_per_branch: 4, features: "{}" }],
  branches: [{ id: "b1", tenant_id: "c1", code: "NBO", name: "Nairobi", status: "active" }], devices: [{ device_id: "d1", tenant_id: "c1", branch_id: "b1", label: "Counter 1", status: "ACTIVE", app_version: "0.1.0", last_sync_at: "2020-01-01T00:00:00Z", lic_status: "ACTIVE", expires_at: soon, grace_days: 3, lock_level: "A" }],
  users: [{ id: "u1", tenant_id: "c1", branch_id: "b1", name: "Amina Owner", role: "owner", status: "active", email: "owner@x.test", approval: "approved" }, { id: "u2", tenant_id: "c1", branch_id: "b1", name: "New Person", role: "manager", status: "disabled", email: "new@x.test", approval: "pending" }],
  viewers: [{ id: "phone", tenant_id: "c1", name: "Phone", status: "ACTIVE" }] }, audit: { audit: [{ at: "2027-01-01T10:00:00Z", action: "licence.company", detail: "{\"extend_days\":30,\"payment_reference\":\"QWE123\"}" }] }, releases: { releases: [], minimum_version: "" } };
const asked = [];
global.fetch = async (path, opts = {}) => { asked.push([opts.method || "GET", path, opts.body]); const key = path.split("?")[0].split("/").pop(); return { status: 200, ok: true, json: async () => answers[key] || {} }; };
const tick = () => new Promise((r) => setImmediate(r));
const text = () => els.view.textContent;
const buttons = (root) => { const out = []; walk(root, (n) => { if (n.tag === "button") out.push(n); }); return out; };
const inputs = (root) => { const out = []; walk(root, (n) => { if (n.tag === "input") out.push(n); }); return out; };
const must = (cond, msg) => { if (!cond) { console.error(msg + "\n" + text()); process.exit(1); } };
(async () => {
  (0, eval)(script);
  await tick(); await tick();
  must(!els.shell.hidden && els.loginview.hidden, "not signed in with the saved token");
  for (const expected of ["Overview", "Nairobi Cargo: subscription due in 3 days", "has not connected for", "New Person".length ? "waiting for approval" : "", "Quiet Ltd has no computer registered yet", "Needs your attention"]) must(text().includes(expected), `overview lacks "${expected}"`);
  location.hash = "#/clients"; await tick();
  must(text().includes("Nairobi Cargo") && text().includes("Quiet Ltd") && text().includes("Due in 3 days"), "clients page");
  const wizardButton = buttons(els.view).find((b) => b.textContent === "+ New client"); wizardButton.onclick(); await tick();
  must(text().includes("Owner's email"), "the new-client form did not open");
  location.hash = "#/client/c1"; await tick();
  for (const [tab, expected] of [["Subscription", "Record a payment"], ["Computers (1)", "Counter 1"], ["People (2)", "Set password"], ["Phones", "/view"], ["Settings", "What this client can use"]]) {
    buttons(els.view).find((b) => b.textContent === tab).onclick(); await tick();
    must(text().includes(expected), `client tab ${tab} lacks "${expected}"`);
  }
  buttons(els.view).find((b) => b.textContent === "People (2)").onclick(); await tick();
  const setPassword = buttons(els.view).find((b) => b.textContent === "Set password"); setPassword.onclick(); await tick();
  must(text().includes("New password for Amina Owner"), "the password form did not open");
  const box = inputs(els.view).find((i) => i.placeholder.startsWith("New password")); must(box, "no password box");
  buttons(els.view).find((b) => b.textContent === "Make one").onclick(); must(box.value.length === 8, "Make one did not fill the box");
  box.value = "short"; const save = buttons(els.view).find((b) => b.textContent === "Save password"); await save.onclick(); await tick();
  must(els.msg.textContent.includes("at least 8"), "a short password was not refused: " + els.msg.textContent);
  box.value = "owner-pass-1"; await save.onclick(); await tick(); await tick(); await tick();
  const reset = asked.find(([m, p]) => m === "POST" && p.endsWith("/reset-pin")); must(reset, "no reset request was sent");
  const sent = JSON.parse(reset[2]); must(/^[0-9a-f]{32}\$[0-9a-f]{64}$/.test(sent.pin_hash) && sent.must_change === true && !JSON.stringify(sent).includes("owner-pass-1"), "the request is wrong or carries the password itself: " + reset[2]);
  must(els.notice.textContent.includes("owner-pass-1"), "the new password is not kept on screen");
  location.hash = "#/tools"; await tick(); await tick();
  must(text().includes("Backups and releases") && text().includes("Program releases"), "tools page");
  console.log("admin page smoke ok: " + asked.length + " requests");
})().catch((e) => { console.error(e.stack || e.message); process.exit(1); });
