// Runs the phone page's own script against a tiny fake browser and canned answers, to catch runtime mistakes (not just syntax) in every tab.
const fs = require("fs");
const html = fs.readFileSync(process.argv[2], "utf8");
const script = /<script>([\s\S]*)<\/script>/.exec(html)[1];
class Node_ { constructor(tag) { this.tag = tag; this.kids = []; this.attrs = {}; this.hidden = false; this.className = ""; this.value = ""; this._text = ""; }
  append(...k) { for (const x of k) this.kids.push(x); } replaceChildren(...k) { this.kids = k; } setAttribute(k, v) { this.attrs[k] = v; } remove() {} replaceWith(other) { this.replaced = other; }
  set textContent(v) { this._text = v; this.kids = []; } get textContent() { return this._text + this.kids.map((k) => (k instanceof Node_ ? k.textContent : String(k._data ?? k))).join(" "); } }
const els = {};
global.document = { getElementById: (id) => (els[id] ||= new Node_("div")), createElement: (t) => new Node_(t), createTextNode: (s) => ({ _data: s }), body: new Node_("body") };
global.Node = Node_;
global.window = { scrollTo() {} };
global.addEventListener = () => {};
const store = {};
global.sessionStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; }, removeItem: (k) => { delete store[k]; } };
global.setInterval = () => 0; global.setTimeout = (f) => 0; global.clearTimeout = () => {};
const answers = {
  login: { token: "t", name: "Boss" },
  attachment: { mime: "image/jpeg", data_b64: "AAAA" },
  overview: { date: "2027-01-01", shipments_created: 3, payments_by_currency: [{ currency: "KES", method: "mpesa", total_minor: 100000, entries: 1 }, { currency: "USD", method: "cash", total_minor: 5000, entries: 1 }],
    cash_exchanges: [{ kind: "change_given", from_currency: "KES", to_currency: "KES", from_minor: 150000, to_minor: 50000 }], owed_by_currency: [{ currency: "KES", shipments: 2, owed_minor: 120000 }, { currency: "USD", shipments: 1, owed_minor: 20000 }],
    status_counts: [{ status: "PACKED", n: 2 }, { status: "DELIVERED", n: 1 }], licence: { locked: true, message: "Locked for non-payment" }, as_of: "2027-01-01T10:00:00Z" },
  shipments: { shipments: [{ id: "a", ref: "LBC-NBO-2027-000001", derived_status: "PACKED", customer: "Ali", carrier: "DHL", tracking_no: "T1" }], as_of: "2027-01-01T10:00:00Z" },
  balances: { balances: [{ id: "a", ref: "LBC-NBO-2027-000001", currency: "KES", owed_minor: 70000, customer: "Ali", status: "PACKED" }] },
  health: { devices: [{ label: "Counter", device_id: "x", last_sync_at: "2027-01-01T09:00:00Z", locked: false }] },
  shipment: { shipment: { ref: "LBC-NBO-2027-000001", status: "DELIVERED", currency: "KES", customer: "Ali", phone: "0700", carrier: "DHL", tracking_no: "T1", recipient: "{\"name\":\"Amina\",\"city\":\"Mogadishu\",\"country\":\"Somalia\"}", locked: true },
    packages: [{ package_ref: "LBC-NBO-2027-000001-P01", weight_g: 2500, description: "Clothes" }], charges: [{ kind: "freight", description: "", amount_minor: 100000, currency: "KES" }], payments: [{ entry_type: "payment", amount_minor: 30000, currency: "KES", method: "mpesa", created_at: "2027-01-01T08:00:00Z" }],
    events: [{ type: "CREATED", occurred_at: "2027-01-01T07:00:00Z", who: "Counter", note: "", validation_state: "accepted" }, { type: "HANDED_TO_CARRIER", occurred_at: "2027-01-01T09:00:00Z", who: "Warehouse", note: "Handed over", validation_state: "accepted" }],
    invoices: [{ invoice_no: "INV-NBO-2027-000001", total_minor: 100000, currency: "KES", status: "voided", void_reason: "Wrong customer" }],
    attachments: [{ id: "f1", kind: "delivery_photo", filename: "proof.jpg", mime: "image/jpeg", size_bytes: 120000 }, { id: "f2", kind: "document", filename: "scan.pdf", mime: "application/pdf", size_bytes: 9000 }],
    manifests: [{ manifest_no: "MAN-NBO-2027-000001", carrier: "DHL", status: "dispatched", handed_to_name: "Courier Joe", packages_counted: 1 }], delivery: { receiver_name: "Amina Hassan", delivered_on: "2027-01-01" },
    totals: { currency: "KES", billed_minor: 100000, paid_minor: 30000, balance_minor: 70000 } },
};
const asked = [];
global.fetch = async (path, opts = {}) => { asked.push([opts.method || "GET", path]); const key = path.split("?")[0].split("/").pop(); return { status: 200, ok: true, json: async () => answers[key] || {} }; };
(async () => {
  (0, eval)(script);                                   // sign-in screen first
  await new Promise((r) => setImmediate(r));
  const text = () => els.main.textContent;
  if (!/Sign in/.test(text())) throw new Error("no sign-in screen: " + text());
  const goButton = els.main.kids.find((k) => k.tag === "button");
  const [viewerInput, pinInput] = els.main.kids.filter((k) => k.tag === "input"); viewerInput.value = "boss"; pinInput.value = "482913";
  await goButton.onclick();
  await new Promise((r) => setImmediate(r));
  for (const expected of ["Today 2027-01-01", "KES 1,000.00", "USD 50.00", "Change given back", "KES 1,200.00", "USD 200.00", "Packed"]) if (!text().includes(expected)) throw new Error(`today page lacks "${expected}": ${text()}`);
  if (els.banner.hidden || !els.banner.textContent.includes("Locked for non-payment")) throw new Error("the licence banner is not shown");
  for (const [tab, expected] of [["find", "LBC-NBO-2027-000001"], ["status", "Packed (2)"], ["owed", "Owed in KES"], ["health", "Counter"]]) {
    const button = els.nav.kids.find((k) => k.onclick && ({ find: "Find", status: "Status", owed: "Owed", health: "Computers" }[tab] === k.textContent));
    await button.onclick(); await new Promise((r) => setImmediate(r)); await new Promise((r) => setImmediate(r));
    if (!text().includes(expected)) throw new Error(`${tab} page lacks "${expected}": ${text()}`);
  }
  const owedButton = els.nav.kids.find((k) => k.textContent === "Owed"); await owedButton.onclick(); await new Promise((r) => setImmediate(r)); await new Promise((r) => setImmediate(r));
  const item = els.main.kids.find((k) => k.tag === "button"); await item.onclick(); await new Promise((r) => setImmediate(r)); await new Promise((r) => setImmediate(r));
  for (const expected of ["Where it has been", "Handed to the carrier", "Warehouse", "Courier Joe", "Amina Hassan", "Balance", "KES 700.00", "Details locked after handover", "Invoice INV-NBO-2027-000001 (VOIDED: Wrong customer)", "Delivery photo: proof.jpg (117 KB)", "open on the computer"]) if (!text().includes(expected)) throw new Error(`detail lacks "${expected}": ${text()}`);
  const findButtons = (node, out = []) => { if (node.tag === "button") out.push(node); for (const k of node.kids || []) if (k instanceof Node_) findButtons(k, out); return out; };
  const show = findButtons(els.main).find((b) => b.textContent === "Show photo");
  if (!show) throw new Error("no Show photo button");
  await show.onclick({ target: show }); await new Promise((r) => setImmediate(r));
  if (!show.replaced || show.replaced.attrs.src !== "data:image/jpeg;base64,AAAA") throw new Error("the photo was not shown");
  const nonRead = asked.filter(([m, p]) => m !== "GET" && !p.endsWith("/login"));
  if (nonRead.length) throw new Error("the page sent a non-read request: " + JSON.stringify(nonRead));
  console.log("viewer page smoke ok: " + asked.length + " requests, all reads except sign-in");
})().catch((e) => { console.error(e.message); process.exit(1); });
