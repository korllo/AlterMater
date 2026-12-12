// Browser checks for the temporary backend created by check_web.py.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");
const cfg = JSON.parse(fs.readFileSync(0, "utf8"));
const { origin, mac, second } = cfg;
const marker = "[data-display-report]";
const errors = [];
let passed = 0;
const pass = (name) => console.log("ok", ++passed, name);

async function session(browser, token, width) {
  const context = await browser.newContext({ viewport: { width, height: 960 }, serviceWorkers: "block" });
  await context.addCookies([{ name: cfg.cookie, value: token, url: origin, httpOnly: true }]);
  await context.route("**/*", route => new URL(route.request().url()).origin === origin
    ? route.continue() : route.abort());
  const page = await context.newPage();
  page.on("pageerror", error => errors.push(error.name));
  page.setDefaultTimeout(8500);
  return page;
}

async function device(fields) {
  const query = new URLSearchParams({
    mac, fw: "tfx1-0.4.16", cap: "ack1", page_layout: 1, page: "agent",
    reminders: 1, speech: 1, voice16: 1, rev: 0, rc: 9, ra: 15, rp: "agent", ...fields,
  });
  const response = await fetch(origin + "/api/v1/device/sync?" + query,
    { redirect: "error", headers: { "X-TFX-Device-Key": cfg.key } });
  assert.equal(response.status, 200);
  return response.json();
}

async function expectReport(page, sync, target, drawn) {
  const panel = page.locator(marker);
  const expected = [sync, target, drawn];
  try {
    await page.waitForFunction(([selector, values]) => {
      const el = document.querySelector(selector);
      return el && !el.hidden && values.every((v, i) => el.querySelectorAll("dd")[i]?.textContent === v);
    }, [marker, expected]);
  } catch {
    const actual = await panel.locator("dd").allTextContents();
    assert.fail("Expected " + expected.join(" / ") + ", saw " + (actual.join(" / ") || "no report"));
  }
  assert.equal(await panel.count(), 1);
  assert.equal(await panel.getAttribute("role"), "status");
  assert.equal(await panel.getAttribute("aria-atomic"), "true");
}

async function capture(page, name) {
  const report = page.locator(marker);
  await report.scrollIntoViewIfNeeded();
  assert.ok(await report.evaluate(el => {
    const bounds = el.getBoundingClientRect();
    return bounds.left >= 0 && bounds.right <= innerWidth + 1 &&
      [...el.querySelectorAll("dt,dd,p")].every(n => n.scrollWidth <= n.clientWidth + 1);
  }), name + " must fit");
  if (cfg.shots) await page.screenshot({ path: path.join(cfg.shots, name + ".png") });
}

async function switchTo(page, picker, next) {
  await Promise.all([
    page.waitForURL(url => url.searchParams.get("mac") === next),
    page.locator(picker).selectOption(next),
  ]);
}

async function check(browser) {
  const portal = await session(browser, cfg.buyer, 1280);
  const admin = await session(browser, cfg.merchant, 1440);
  const url = origin + "/?mac=" + mac + "#device";
  const settings = origin + "/admin/?mac=" + mac + "#settings";
  await Promise.all([portal.goto(url), admin.goto(settings)]);
  await portal.locator('#quick [data-p="agent"]').click();
  await portal.locator("#toasts").waitFor();
  const toast = await portal.locator("#toasts").innerText();
  console.log("Page action:", toast.slice(0, 70));
  assert.ok(toast.includes("Page requested") && !toast.includes("Switched to"));
  await expectReport(portal, "Sync pending", "Agent Status Lights", "Clock");
  assert.equal(await portal.locator("#quick :focus").getAttribute("data-p"), "agent");
  await capture(portal, "portal-pending");
  pass("Save requests a switch without claiming it was drawn");

  const offered = await device({ page: "clock", rp: "clock" });
  assert.deepEqual(offered.cmd, ["PAGE:agent"]);
  await device({ rev: offered.rev, ack: offered.cmd_id, rp: "clock" });
  await admin.locator("#refresh").click();
  await expectReport(admin, "Up to date", "Agent Status Lights", "Clock");
  await expectReport(portal, "Up to date", "Agent Status Lights", "Clock");
  assert.equal(await portal.locator(".stage-meta .pg").innerText(), "Clock");
  await capture(admin, "merchant-ack");
  await capture(portal, "portal-ack");
  assert.ok((await portal.locator(marker + " p").innerText()).includes("Agent Status Lights"));
  pass("Portal poll and merchant refresh both distinguish ACK from render");

  await device({ rev: offered.rev });
  await expectReport(portal, "Up to date", "Agent Status Lights", "Agent Status Lights");
  assert.equal(await portal.locator(".stage-meta .pg").innerText(), "Agent Status Lights");
  await admin.locator("#refresh").click();
  await expectReport(admin, "Up to date", "Agent Status Lights", "Agent Status Lights");
  pass("Both clients read the new drawing");

  await switchTo(admin, "#settingsDevice", second);
  await expectReport(admin, "Up to date", "Clock", "Clock");
  await switchTo(portal, "#targetDevice", second);
  await expectReport(portal, "Up to date", "Clock", "Clock");
  pass("Device pickers replace the previous report");

  await switchTo(admin, "#settingsDevice", cfg.unowned);
  await expectReport(admin, "Offline", "Clock", "Offline");
  await capture(admin, "merchant-offline");
  pass("Merchant sees the offline device without an old drawing");

  await portal.goto(origin + "/?mac=" + cfg.unowned + "#device");
  await portal.locator("#view .empty").waitFor();
  assert.equal(await portal.locator(marker).count(), 0);
  pass("Unowned display does not leak a report");

  await portal.goto(url.replace("#device", "#display"));
  await portal.locator("#bright").press("ArrowLeft");
  await expectReport(portal, "Sync pending", "Agent Status Lights", "Agent Status Lights");
  pass("Page match does not confirm brightness");

  const rev = (await device({ rev: offered.rev })).rev;
  await device({ rev, rp: "weather_alert" });
  await portal.goto(url);
  await expectReport(portal, "Up to date", "Agent Status Lights", "Weather alert");
  for (const width of [320, 390, 768]) {
    await portal.setViewportSize({ width, height: 844 });
    await capture(portal, "portal-alert-" + width);
  }
  pass("Weather alert fits compact, phone and tablet views");

  await device({ rev, ra: 120000 });
  await expectReport(portal, "Up to date", "Agent Status Lights", "Report expired");
  await device({ rev, rc: 0 });
  await expectReport(portal, "Up to date", "Agent Status Lights", "No report");
  pass("Expired and unknown drawings remove old page names");

  await device({ rev });
  await expectReport(portal, "Up to date", "Agent Status Lights", "Agent Status Lights");
  const stateURL = "**/api/v1/admin/state?*";
  await portal.route(stateURL, r => r.fulfill({ status: 503, json: { ok: false } }));
  await portal.locator(marker).getByText("Display status unavailable").waitFor();
  assert.equal(await portal.locator(marker + " dd").count(), 0);
  await portal.unroute(stateURL);
  await expectReport(portal, "Up to date", "Agent Status Lights", "Agent Status Lights");
  pass("Failed poll clears prior readings and the next poll recovers");

  // A slow response must never replace a newer report. Hold the real pre-alert
  // read until a later poll has observed the alert and then release the first.
  let release, started;
  const gate = new Promise(resolve => { release = resolve; });
  const waiting = new Promise(resolve => { started = resolve; });
  await portal.route(stateURL, async route => {
    const response = await route.fetch();
    started();
    await gate;
    await route.fulfill({ response });
  }, { times: 1 });
  await waiting;
  await device({ rev, rp: "weather_alert" });
  await expectReport(portal, "Up to date", "Agent Status Lights", "Weather alert");
  const late = portal.waitForResponse(stateURL);
  release();
  await (await late).finished();
  await portal.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  assert.equal(await portal.locator(marker + " dd").last().innerText(), "Weather alert");
  pass("Out-of-order Portal reads preserve the latest report");

  // Exercise the fallback for an incompatible or mismatched response.
  await admin.route(stateURL, async route => {
    const response = await route.fetch();
    const json = await response.json();
    json.device.mac = mac;
    await route.fulfill({ response, json });
  });
  await admin.reload();
  await admin.locator("#settingsDevice").waitFor();
  assert.equal(await admin.locator(marker + ":visible").count(), 0);
  await admin.unroute(stateURL);
  pass("Merchant selection rejects another device's report");

  for (const page of [admin, portal]) {
    await page.route(stateURL, async r => {
      const response = await r.fetch();
      const json = await response.json();
      delete json.display_status;
      await r.fulfill({ response, json });
    });
    await page.reload();
    await page.locator(page === portal ? "#quick button" : "#settingsDevice").first().waitFor();
    assert.equal(await page.locator(marker + ":visible").count(), 0);
  }
  assert.deepEqual(errors, []);
  pass("Older backend keeps both pages usable without a report");
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME_BIN || undefined,
    args: ["--disable-background-networking", "--disable-sync"] });
  try {
    await check(browser);
    console.log("PASS", passed, "checks on Chromium", browser.version());
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error.stack); process.exitCode = 1; });
