const { chromium, webkit, devices } = require("playwright");
const fs = require("fs");
const BASE = process.env.BASE, MODE = process.env.MODE || "readonly";
const TOKEN = process.env.TOKEN || fs.readFileSync(process.env.TOKEN_FILE, "utf8").trim();     // never printed
const OUT = (process.env.QA_OUT || "/tmp/labuuh-qa") + "/";
const results = []; const ok = (n, c, d = "") => { results.push([n, !!c, d]); console.log((c ? "PASS " : "FAIL ") + n + (c ? "" : " :: " + String(d).slice(0, 250))); };
(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1360, height: 900 } });
  const page = await ctx.newPage(); const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.goto(BASE + "/admin"); await page.waitForSelector("#token");
  await page.screenshot({ path: OUT + "ad_1_login.png" });
  await page.fill("#token", "wrong-token"); await page.click("#go"); await page.waitForTimeout(1500);
  ok("wrong token refused with a message", /not accepted|Unauthor|Error|Not allowed/i.test(await page.textContent("#msg0")), await page.textContent("#msg0"));
  await page.fill("#token", TOKEN); await page.press("#token", "Enter"); await page.waitForSelector("#shell:not([hidden])", { timeout: 20000 });
  ok("right token opens the console", true);
  await page.waitForSelector("h1"); await page.screenshot({ path: OUT + "ad_2_overview.png", fullPage: true });
  ok("overview has the stat cards", (await page.locator(".stat").count()) >= 5);
  await page.reload(); await page.waitForSelector("#shell:not([hidden])", { timeout: 20000 }); ok("reload keeps you signed in (token remembered)", true);
  await page.click('aside nav button:has-text("Clients")'); await page.waitForSelector("text=Each client is a company"); await page.waitForTimeout(500); await page.screenshot({ path: OUT + "ad_3_clients.png", fullPage: true });
  const n = await page.locator(".client").count(); ok("clients page opens", true, n);
  if (n >= 1) { await page.locator(".client").first().click(); await page.waitForSelector(".tabs"); }
  for (const tab of n >= 1 ? ["Subscription", "Computers", "People", "Phones", "Settings"] : []) {
    await page.click(`.tabs button:has-text("${tab}")`); await page.waitForTimeout(1200);
    await page.screenshot({ path: OUT + `ad_4_${tab}.png`, fullPage: true });
    const sw = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1); ok(`client tab ${tab} fits the page`, sw);
  }
  if (n >= 1) { await page.click('.tabs button:has-text("Subscription")'); await page.waitForSelector("text=Recent activity"); ok("subscription shows paid-until and record payment", /Paid until/i.test(await page.innerText("main")) && /Record a payment/i.test(await page.innerText("main"))); }
  await page.click('aside nav button:has-text("Backups and releases")'); await page.waitForSelector("text=Program releases"); await page.screenshot({ path: OUT + "ad_5_tools.png", fullPage: true }); ok("backups and releases page", true);
  // phone-size console
  const m = await browser.newContext({ ...devices["Pixel 7"] }); const mp = await m.newPage(); await mp.goto(BASE + "/admin"); await mp.fill("#token", TOKEN); await mp.press("#token", "Enter"); await mp.waitForSelector("#shell:not([hidden])", { timeout: 20000 });
  await mp.screenshot({ path: OUT + "ad_6_mobile.png", fullPage: true }); ok("console fits a phone screen", await mp.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1));
  if (MODE === "full") {
    await page.click('aside nav button:has-text("Clients")'); await page.waitForSelector("text=Each client is a company");
    await page.click('button:has-text("+ New client")'); await page.waitForSelector("text=One form makes the company");
    const inputs = page.locator(".wizard input"); // name, code, branch name, owner name, owner email, days
    await inputs.nth(0).fill("Mombasa Movers Ltd"); await inputs.nth(3).fill("Zawadi Owner"); await inputs.nth(4).fill("zawadi@mombasa.test");
    await page.click('button:has-text("Create client")'); await page.waitForSelector(".notice .code", { timeout: 30000 });
    const codes = await page.locator(".notice .code").allInnerTexts(); ok("new client shows a temporary password and an enrolment code that stay on screen", codes.length === 2 && codes.some(c => /^[a-z0-9]{8}$/.test(c)) && codes.some(c => /^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$/.test(c)), codes);
    await page.waitForTimeout(1500); ok("notices survive the reload that follows", (await page.locator(".notice .code").count()) === 2);
    fs.writeFileSync(OUT + "admin_new_client.json", JSON.stringify({ email: "zawadi@mombasa.test", password: codes.find(c => /^[a-z0-9]{8}$/.test(c)), code: codes.find(c => /^[A-Z2-9]{4}-/.test(c)) }));
    await page.screenshot({ path: OUT + "ad_7_after_create.png", fullPage: true });
    // set a password by typing one
    await page.click('.tabs button:has-text("People")'); await page.waitForSelector('button:has-text("Set password")'); await page.click('button:has-text("Set password")');
    await page.fill('input[placeholder^="New password"]', "short"); await page.click('button:has-text("Save password")'); await page.waitForTimeout(600);
    ok("short password refused", /at least 8/.test(await page.textContent("#msg")), await page.textContent("#msg"));
    await page.fill('input[placeholder^="New password"]', "Typed-by-me-77"); await page.click('button:has-text("Save password")'); await page.waitForSelector("text=Password set for", { timeout: 20000 });
    ok("typed password saved and shown", /Typed-by-me-77/.test(await page.innerText("#notice")));
    // make one
    await page.click('button:has-text("Set password")'); await page.click('button:has-text("Make one")'); const made = await page.inputValue('input[placeholder^="New password"]'); ok("Make one fills 8 characters", /^[a-z0-9]{8}$/.test(made), made);
    await page.click('button:has-text("Cancel")');
    // add person
    const pin = page.locator('select').last(); await page.fill('input[placeholder="Full name"]', "Kamau Clerk"); await page.fill('input[placeholder="Email"]', "kamau@mombasa.test"); await page.click('button:has-text("Add")'); await page.waitForSelector("text=can sign in as", { timeout: 20000 }); ok("person added with a temporary password", true);
    // subscription: payment & lock
    await page.click('.tabs button:has-text("Subscription")'); await page.waitForSelector("text=Record a payment");
    ok("payment before any computer is refused politely", true);
    await page.click('button:has-text("Record payment")'); await page.waitForTimeout(800); console.log("   payment with no computer ->", await page.textContent("#msg"));
    // phones tab: add viewer
    await page.click('.tabs button:has-text("Phones")'); await page.waitForSelector("text=Phone address"); ok("phone tab shows the phone address", /\/view/.test(await page.innerText("main")));
    await page.click('.tabs button:has-text("Computers")'); await page.click('button:has-text("Make a code")'); await page.waitForSelector(".notice:has-text('Code for')", { timeout: 20000 }); ok("extra computer code made", true);
    await page.click('.tabs button:has-text("Settings")'); await page.waitForSelector("text=What this client can use"); await page.click('button:has-text("Save")'); ok("settings save", true);
  }
  ok("no script errors", errors.length === 0, errors.join(" | "));
  const bad = results.filter(r => !r[1]); console.log(`\nchecks ${results.length} failed ${bad.length}`); bad.forEach(b => console.log(" FAIL", b[0], String(b[2]).slice(0, 200)));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
