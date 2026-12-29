/**
 * The interface in a real browser, each test with its own server and database.
 *
 * Usage: node --test tests/browser/app.test.js (needs Playwright with Chromium and the Python packages)
 */

const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");
const { after, before, describe, test } = require("node:test");
const { chromium, devices } = require("playwright");

const ROOT = path.resolve(__dirname, "..", "..");
const DESKTOP = { viewport: { width: 1440, height: 900 }, locale: "en-US" };

let browser;
before(async () => (browser = await chromium.launch()));
after(() => browser.close());

const freePort = () =>
  new Promise((resolve) => {
    const probe = net.createServer().listen(0, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });

/** Start a server and open a page. Problems in the page fail the test. */
async function open(t, { env = {}, context = DESKTOP, script = null } = {}) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "panelcraft-"));
  const url = `http://127.0.0.1:${await freePort()}`;
  const server = spawn(process.env.PYTHON || "python3", ["packaging/run_backend.py", "--port", new URL(url).port], {
    cwd: ROOT,
    env: { ...process.env, PYTHONPATH: ROOT, PANELCRAFT_DB_PATH: path.join(folder, "test.db"), ...env },
    stdio: ["ignore", "inherit", "inherit"],
  });
  const tab = await browser.newContext(context);
  t.after(async () => {
    await tab.close();
    server.kill();
    await new Promise((resolve) => (server.exitCode === null ? server.once("exit", resolve) : resolve()));
    fs.rmSync(folder, { recursive: true });
  });
  const deadline = Date.now() + 30_000;
  while (!(await fetch(`${url}/api/health`).catch(() => null))?.ok) {
    assert.ok(Date.now() < deadline && server.exitCode === null, "the server did not start");
    await new Promise((resolve) => setTimeout(resolve, 100));
  }

  const page = await tab.newPage();
  page.setDefaultTimeout(10_000);
  const problems = [];
  page.on("pageerror", (err) => problems.push(err.stack));
  page.on("dialog", (dialog) => problems.push(`dialog: ${dialog.message()}`) && dialog.dismiss());
  // The browser itself reports every answer such as 401, also those that belong to a test.
  page.on("console", (msg) => msg.type() === "error" && !/status of 4/.test(msg.text()) && problems.push(msg.text()));
  page.on("response", (res) => res.status() >= 500 && problems.push(`${res.status()} ${res.url()}`));
  if (script) await page.addInitScript(script, url);
  await page.goto(url);
  const saved = async () => {
    await page.waitForTimeout(50);
    await page.waitForFunction(() => /(saved|저장됨)$/.test(document.getElementById("saveState").textContent.trim()));
  };
  return { page, url, saved, check: () => assert.deepEqual(problems, []) };
}

/** What Capacitor adds to the page. ``openDocuments`` is false on Android versions that protect the folder. */
function phoneShell(serverUrl) {
  localStorage.setItem("panelcraft_server", serverUrl);
  window.calls = [];
  window.openDocuments = true;
  window.Capacitor = {
    isNativePlatform: () => true,
    Plugins: {
      Filesystem: {
        writeFile: async (file) => {
          if (file.directory === "DOCUMENTS" && !window.openDocuments) throw new Error("EACCES");
          window.calls.push(`${file.directory}:${file.path}:${atob(file.data).length > 500}`);
          return { uri: `file:///${file.directory}/${file.path}` };
        },
      },
      Share: {
        share: async ({ files }) => {
          window.calls.push(files[0]);
          throw new Error("Share canceled");
        },
      },
    },
  };
}

describe("interface", { concurrency: 3 }, () => {
  test("every step opens and a change reaches all results", async (t) => {
    const { page, saved, check } = await open(t);
    await page.waitForSelector("#view .panel");

    const quantity = page.locator("[data-field=quantity]").first();
    const old = await quantity.inputValue();
    const cost = await page.locator(".metric-value").last().textContent();
    await quantity.fill("9");
    await quantity.press("Tab");
    await saved();
    assert.notEqual(await page.locator(".metric-value").last().textContent(), cost);
    await page.keyboard.press("Control+z");
    await page.waitForFunction((value) => document.querySelector("[data-field=quantity]").value === value, old);
    await page.keyboard.press("Control+Shift+z");
    await page.waitForFunction(() => document.querySelector("[data-field=quantity]").value === "9");
    await saved();

    for (const [tab, content] of Object.entries({
      sizing: "[data-part=bom] tbody tr", plc: ".data-table tbody tr", schematic: ".drawing svg", layout: ".layout-comp", verify: ".rule", revisions: ".panel",
    })) {
      await page.click(`#sidebar [data-tab=${tab}]`);
      await page.waitForSelector(`#view ${content}`);
    }
    await page.reload();
    await page.click("#sidebar [data-tab=loads]");
    assert.equal(await quantity.inputValue(), "9");
    check();
  });

  test("text from users is never run as HTML", async (t) => {
    const { page, saved, check } = await open(t);
    const attack = `"><img src=x onerror=alert(1)>`;
    await page.locator("[data-field=name]").first().fill(attack);
    await page.fill("[data-setting=name]", attack);
    await page.keyboard.press("Tab");
    await saved();
    for (const tab of ["sizing", "plc", "schematic", "layout", "verify", "revisions", "loads"]) {
      await page.click(`#sidebar [data-tab=${tab}]`);
      await page.waitForSelector("#view .panel");
      assert.equal(await page.locator("img[src=x]").count(), 0, tab);
    }
    assert.equal(await page.locator("[data-field=name]").first().inputValue(), attack);
    check();
  });

  test("language and theme are kept, files can be exported", async (t) => {
    const { page, check } = await open(t);
    await page.click(".lang-switch button:has-text('KO')");
    await page.click("#settingsMenu summary");
    await page.click("[data-theme-choice=dark]");
    await page.reload();
    await page.waitForSelector("#sidebar :text('회로도')");
    assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), "dark");

    for (const format of ["package_zip", "bom_csv", "schedules_xlsx"]) {
      await page.click("#exportMenu summary");
      const [file] = await Promise.all([page.waitForEvent("download"), page.click(`[data-export=${format}]`)]);
      assert.ok(fs.statSync(await file.path()).size > 500, format);
    }
    await page.click("#exportMenu summary");
    const [report] = await Promise.all([page.waitForEvent("popup"), page.click("[data-export=dossier_html]")]);
    await report.waitForSelector("h1");
    check();
  });

  test("a server asks for a password", async (t) => {
    const { page, check } = await open(t, {
      env: { PANELCRAFT_AUTH_REQUIRED: "true", PANELCRAFT_ADMIN_EMAIL: "admin@example.com", PANELCRAFT_ADMIN_PASSWORD: "a-long-password" },
    });
    await page.fill("[name=email]", "admin@example.com");
    await page.fill("[name=password]", "not-the-password");
    await page.click("[type=submit]");
    await page.waitForSelector(".modal-error:visible");
    await page.fill("[name=password]", "a-long-password");
    await page.click("[type=submit]");
    await page.waitForSelector("[data-command=new-project]");
    check();
  });

  test("the pages fit on a phone", async (t) => {
    const { page, check } = await open(t, { context: { ...devices["Pixel 7"], locale: "ko-KR" } });
    for (const tab of ["loads", "sizing", "plc", "schematic", "layout", "verify", "revisions"]) {
      await page.locator(`#sidebar [data-tab=${tab}]`).tap();
      await page.waitForSelector("#view .panel");
      const [content, screen] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
      assert.ok(content <= screen, `${tab}: ${content} > ${screen}`);
    }
    check();
  });

  test("the Android app saves and shares files", async (t) => {
    const { page, check } = await open(t, { context: { ...devices["Pixel 7"], locale: "en-US" }, script: phoneShell });
    const save = async () => {
      await page.click("#exportMenu summary");
      await page.click("[data-export=bom_csv]");
    };
    await save();
    await page.click(".toast-action");
    const [saved, shared] = await page.evaluate(() => window.calls);
    assert.match(saved, /^DOCUMENTS:PanelCraft AI\/.+\.csv:true$/);
    assert.match(shared, /^file:\/\/\/DOCUMENTS\/PanelCraft AI\/.+\.csv$/);

    await page.evaluate(() => Object.assign(window, { calls: [], openDocuments: false }));
    await save();
    await page.waitForFunction(() => window.calls.length === 2);
    assert.match((await page.evaluate(() => window.calls))[1], /^file:\/\/\/CACHE\/.+\.csv$/);
    check();
  });
});
