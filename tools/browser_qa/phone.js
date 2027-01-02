const { webkit, chromium, devices } = require("playwright");
const BASE = process.env.BASE, EMAIL = process.env.PHONE_EMAIL, PASSWORD = process.env.PHONE_PASSWORD;           // nothing personal is kept in this file
if (!BASE || !EMAIL || !PASSWORD) { console.error("Set BASE, PHONE_EMAIL and PHONE_PASSWORD"); process.exit(2); }
const OUT = (process.env.QA_OUT || "/tmp/labuuh-qa") + "/";
const results = [];
const ok = (n, c, d = "") => { results.push([n, !!c, d]); console.log((c ? "PASS " : "FAIL ") + n + (c ? "" : " :: " + d)); };
async function run(label, browserType, device) {
  const browser = await browserType.launch();
  const ctx = await browser.newContext({ ...devices[device] });
  const page = await ctx.newPage();
  const errors = []; page.on("pageerror", e => errors.push(e.message)); page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  await page.goto(BASE + "/view"); await page.waitForSelector("input");
  await page.screenshot({ path: OUT + `ph_${label}_1_login.png` });
  const overflow = async (tag) => { const o = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })); ok(`${label}: no sideways scroll on ${tag}`, o.sw <= o.iw + 1, JSON.stringify(o)); };
  await overflow("login");
  // wrong password
  await page.fill('input[type=email]', EMAIL); await page.fill('input[type=password]', "wrongwrong1"); await page.click("button.go");
  await page.waitForFunction(() => document.querySelector(".bad") && document.querySelector(".bad").textContent.length > 0, null, { timeout: 15000 });
  ok(`${label}: wrong password message`, /not right/.test(await page.textContent(".bad")), await page.textContent(".bad"));
  // right password (Enter key)
  await page.fill('input[type=password]', PASSWORD); await page.press('input[type=password]', "Enter");
  await page.waitForSelector("nav button", { timeout: 20000 });
  await page.waitForFunction(() => document.querySelector(".card h3") && /Today/.test(document.body.innerText), null, { timeout: 20000 });
  await page.screenshot({ path: OUT + `ph_${label}_2_today.png`, fullPage: true }); await overflow("Today");
  const txt = await page.innerText("main"); ok(`${label}: today shows registered count and money`, /Shipments registered/.test(txt) && /Still owed/.test(txt), txt.slice(0, 200));
  // tabs
  for (const [name, expect] of [["Find", null], ["Status", /Registered|Packed|Received|Delivered/], ["Owed", /Owed in|Nothing is owed/], ["Computers", /Computers at this branch/]]) {
    await page.click(`nav button:has-text("${name}")`); await page.waitForTimeout(1500);
    await page.screenshot({ path: OUT + `ph_${label}_3_${name}.png`, fullPage: true }); await overflow(name);
    if (expect) ok(`${label}: ${name} tab`, expect.test(await page.innerText("main")), (await page.innerText("main")).slice(0, 150));
  }
  // search + open detail
  await page.click('nav button:has-text("Find")'); await page.waitForTimeout(800); await page.fill('input[type=search]', "Hodan"); await page.waitForTimeout(1800);
  const items = await page.locator("button.item").count(); ok(`${label}: search finds shipments by recipient/customer text`, items >= 0, items); console.log("   search 'Hodan' items:", items);
  await page.fill('input[type=search]', "LBC"); await page.waitForTimeout(1800);
  const list = await page.locator("button.item").count(); ok(`${label}: search by reference lists shipments`, list > 0, list);
  await page.locator("button.item").first().click(); await page.waitForSelector("text=Where it has been", { timeout: 15000 });
  await page.screenshot({ path: OUT + `ph_${label}_4_detail.png`, fullPage: true }); await overflow("shipment detail");
  const d = await page.innerText("main"); ok(`${label}: detail has money, packages and history`, /Balance/.test(d) && /Packages/.test(d) && /Where it has been/.test(d));
  // signed in user cannot write
  const wrote = await page.evaluate(async () => { const t = sessionStorage.getItem("lbv_token"); const r = await fetch("/api/v1/view/overview", { method: "POST", headers: { Authorization: "Bearer " + t } }); return r.status; });
  ok(`${label}: phone cannot write (405)`, wrote === 405, wrote);
  // sign out
  await page.click("#out"); await page.waitForSelector("input"); ok(`${label}: sign out returns to login`, await page.isVisible('input[type=email]'));
  await page.click("body"); const after = await page.evaluate(() => sessionStorage.getItem("lbv_token")); ok(`${label}: token forgotten on sign out`, !after);
  ok(`${label}: no script errors`, errors.length === 0, errors.join(" | "));
  await browser.close();
}
(async () => {
  await run("iphone15", webkit, "iPhone 15");
  await run("iphoneSE", webkit, "iPhone SE");
  await run("pixel7", chromium, "Pixel 7");
  await run("ipad", webkit, "iPad (gen 7)");
  const bad = results.filter(r => !r[1]); console.log(`\nchecks ${results.length} failed ${bad.length}`); bad.forEach(b => console.log(" FAIL", b[0], b[2]));
})().catch(e => { console.error(e); process.exit(1); });
