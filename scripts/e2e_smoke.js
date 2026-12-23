#!/usr/bin/env node
/**
 * End-to-end smoke test for the PanelCraft AI web UI (Playwright + Chromium).
 *
 *   PANELCRAFT_DB_PATH=/tmp/e2e.db python3 -m uvicorn backend.main:app --port 8877 &
 *   node scripts/e2e_smoke.js http://127.0.0.1:8877
 *
 * Needs the `playwright` package and its Chromium (`npx playwright install chromium`).
 * Use a fresh database: the test edits the first load of the seeded demo project.
 *
 * Checks: the app loads; each of the 7 tabs opens and renders; an inline quantity edit is
 * saved to the backend and survives a reload; EN → KO → EN language switching works; and
 * no uncaught page errors, failed same-origin requests, or CSP violations happen anywhere.
 * On failure a screenshot and page HTML are written to $E2E_ARTIFACTS (default e2e-artifacts/).
 */
"use strict";

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const BASE = (process.argv[2] || process.env.E2E_BASE_URL || "http://127.0.0.1:8877").replace(/\/$/, "");
const ARTIFACTS = path.resolve(process.env.E2E_ARTIFACTS || "e2e-artifacts");
const TIMEOUT = Number(process.env.E2E_TIMEOUT_MS || 20000);
const TABS = ["loads", "bom", "io", "schematic", "layout", "verify", "revisions"];
// Views that fetch their drawing after rendering.
const DRAWINGS = { schematic: "#schematicStage svg", layout: "#layoutStage svg" };

const problems = [];
let stepName = "start";

async function step(name, fn) {
  stepName = name;
  const t0 = Date.now();
  await fn();
  console.log(`  ✓ ${name} (${Date.now() - t0} ms)`);
}

function watch(page) {
  page.on("pageerror", (err) => problems.push(`[${stepName}] page error: ${err.message}`));
  page.on("console", (msg) => {
    if (msg.type() !== "error") return;
    const text = msg.text();
    // CSP violations are reported only on the console; treat them as failures.
    if (/Content Security Policy|Refused to (load|execute|apply|connect)/i.test(text)) {
      problems.push(`[${stepName}] CSP violation: ${text}`);
    } else {
      console.log(`    (console error) ${text}`);
    }
  });
  page.on("response", (res) => {
    const url = res.url();
    if (url.startsWith(BASE) && res.status() >= 500) problems.push(`[${stepName}] HTTP ${res.status()} ${res.request().method()} ${url}`);
  });
  page.on("requestfailed", (req) => {
    const url = req.url();
    const reason = req.failure()?.errorText || "";
    // Aborts are normal when a view is replaced mid-request.
    if (url.startsWith(BASE) && !/ERR_ABORTED|NS_BINDING_ABORTED/.test(reason)) problems.push(`[${stepName}] request failed: ${url} (${reason})`);
  });
}

async function openTab(page, tab) {
  await page.click(`#nav-${tab}`);
  await page.waitForSelector(`#nav-${tab}[aria-current="page"]`, { timeout: TIMEOUT });
  await page.waitForSelector("#viewContainer .panel", { timeout: TIMEOUT });
  if (DRAWINGS[tab]) await page.waitForSelector(DRAWINGS[tab], { timeout: TIMEOUT });
}

const isProjectSave = (res) => res.request().method() === "POST" && new URL(res.url()).pathname === "/api/projects";

async function main() {
  console.log(`PanelCraft AI e2e smoke → ${BASE}`);
  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "en-US", serviceWorkers: "block" });
  context.setDefaultTimeout(TIMEOUT);
  const page = await context.newPage();
  watch(page);

  try {
    await step("app loads", async () => {
      const res = await page.goto(`${BASE}/`, { waitUntil: "domcontentloaded" });
      if (!res || !res.ok()) throw new Error(`GET / returned ${res && res.status()}`);
      await page.waitForSelector("#viewContainer .panel");
      await page.waitForSelector('#viewContainer [data-field="quantity"]');
    });

    for (const tab of TABS) await step(`tab: ${tab}`, () => openTab(page, tab));

    let edited = null;
    await step("edit a quantity cell and save", async () => {
      await openTab(page, "loads");
      const cell = page.locator('#viewContainer [data-field="quantity"]').first();
      const before = parseInt(await cell.inputValue(), 10) || 1;
      const id = await cell.getAttribute("data-idx");
      edited = { id, value: String(before >= 999 ? before - 1 : before + 1) };
      const saved = page.waitForResponse(isProjectSave);
      await cell.fill(edited.value);
      await cell.press("Tab"); // commits the cell (change event)
      const res = await saved;
      if (!res.ok()) throw new Error(`save returned HTTP ${res.status()}`);
      const body = await res.json();
      const load = body?.project?.loads?.find((l) => l.id === id);
      if (!load || String(load.quantity) !== edited.value) {
        throw new Error(`saved quantity is ${load && load.quantity}, expected ${edited.value}`);
      }
    });

    await step("edit survives a reload", async () => {
      await page.reload({ waitUntil: "domcontentloaded" });
      await openTab(page, "loads");
      const cell = page.locator(`#viewContainer [data-field="quantity"][data-idx="${edited.id}"]`);
      await cell.waitFor();
      const value = await cell.inputValue();
      if (value !== edited.value) throw new Error(`quantity after reload is ${value}, expected ${edited.value}`);
    });

    await step("switch language EN → KO", async () => {
      const enLabel = (await page.textContent("#nav-loads")).trim();
      await page.click("#btnLangKo");
      await page.waitForSelector('#btnLangKo[aria-pressed="true"]');
      await page.waitForFunction(() => document.documentElement.lang === "ko");
      await page.waitForFunction((en) => document.querySelector("#nav-loads").textContent.trim() !== en, enLabel);
      await page.waitForSelector("#viewContainer .panel");
    });

    await step("switch language KO → EN", async () => {
      await page.click("#btnLangEn");
      await page.waitForSelector('#btnLangEn[aria-pressed="true"]');
      await page.waitForFunction(() => document.documentElement.lang === "en");
      await page.waitForSelector("#viewContainer .panel");
    });

    stepName = "settle";
    await page.waitForTimeout(500); // let late async errors surface
    if (problems.length) throw new Error(`${problems.length} problem(s) detected:\n  - ${problems.join("\n  - ")}`);
    console.log("PASS");
  } catch (err) {
    fs.mkdirSync(ARTIFACTS, { recursive: true });
    await page.screenshot({ path: path.join(ARTIFACTS, "failure.png"), fullPage: true }).catch(() => {});
    fs.writeFileSync(path.join(ARTIFACTS, "failure.html"), await page.content().catch(() => ""));
    console.error(`FAIL at step "${stepName}": ${err.message}`);
    if (problems.length && !String(err.message).includes("problem(s) detected")) console.error(`Also:\n  - ${problems.join("\n  - ")}`);
    console.error(`Artifacts: ${ARTIFACTS}`);
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
