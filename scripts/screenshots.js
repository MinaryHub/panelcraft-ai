#!/usr/bin/env node
/**
 * Take the pictures of the README (screenshots/) or of the app stores (dist/store/).
 * Needs Playwright with Chromium and a server with a new database, so that the example projects are unchanged.
 *
 * Usage: PANELCRAFT_DB_PATH=/tmp/shots.db uvicorn backend.main:app &
 *        node scripts/screenshots.js [store]
 */

const fs = require("node:fs");
const path = require("node:path");
const { chromium, devices } = require("playwright");

const URL_ = process.env.PANELCRAFT_URL || "http://127.0.0.1:8000";
const ROOT = path.resolve(__dirname, "..");
const DESKTOP = { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 };

/** A context without the welcome message. */
async function open(browser, options, lang, theme = "light") {
  const context = await browser.newContext(options);
  await context.addInitScript(
    (values) => Object.entries(values).forEach(([key, value]) => localStorage.setItem(`panelcraft_${key}`, value)),
    { lang, theme, welcomed: "1" },
  );
  const page = await context.newPage();
  page.setDefaultTimeout(15_000);
  return page;
}

/** ``show`` scrolls to this part of the step. */
async function step(page, project, tab, show = "") {
  await page.goto(`${URL_}/#${project}/${tab}`);
  await page.reload(); // only the address after the # may have changed
  await page.waitForSelector("#view .panel");
  if (["schematic", "layout"].includes(tab)) await page.waitForSelector("#view .drawing svg");
  if (show) await page.locator(show).first().evaluate((el) => el.scrollIntoView({ block: "end" }));
  await page.waitForTimeout(250);
}

async function readme(browser) {
  const folder = path.join(ROOT, "screenshots");
  const save = (page, name) => page.screenshot({ path: path.join(folder, name) });
  const english = await open(browser, DESKTOP, "en");
  const project = "PRJ-USLOG03";
  await step(english, project, "loads");
  await save(english, "01_specs_and_import_en.png");
  await step(english, project, "sizing");
  await save(english, "02_sizing_and_bom_en.png");
  await step(english, project, "plc");
  await save(english, "03_plc_io_and_interlock_en.png");
  await step(english, project, "schematic", ".drawing");
  await save(english, "04_schematics_iec61082_en.png");
  await step(english, project, "layout", ".drawing");
  await save(english, "05_mounting_plate_2d_layout_en.png");
  await english.click('[data-thermal="1"]');
  await english.locator(".drawing").evaluate((el) => el.scrollIntoView({ block: "end" }));
  await save(english, "06_mounting_plate_thermal_heatmap_en.png");
  await step(english, project, "verify");
  await save(english, "08_design_checks_en.png");
  await english.click("#settingsMenu summary");
  await english.click("[data-command=mcp]");
  await english.selectOption("dialog [name=tool]", "run_engineering_verification");
  await english.click("dialog [data-action=run]");
  await english.waitForTimeout(600);
  await english.locator("dialog .modal-body").evaluate((el) => (el.scrollTop = el.scrollHeight));
  await save(english, "09_mcp_server_playground_en.png");

  const korean = await open(browser, DESKTOP, "ko", "dark");
  await step(korean, "PRJ-SEMI02", "sizing");
  await save(korean, "07_korean_ui_ko.png");
}

const STORE = [
  ["loads", "One list for the whole panel", "Every change updates sizing, parts, PLC, schematics and layout.", "목록 하나로 제어반 전체를", "값을 고치면 용량, 부품, PLC, 회로도, 배치가 함께 바뀝니다."],
  ["sizing", "Sizing and bill of materials", "Short circuit, selectivity, temperature and parts of 7 vendors.", "용량 계산과 부품표", "단락전류, 보호협조, 온도, 전장 제조사 7곳의 부품."],
  ["plc", "PLC rack and I/O list", "Addresses for 6 PLC families, Structured Text and PLCopen XML.", "PLC 랙과 I/O 목록", "6개 기종의 주소, Structured Text, PLCopen XML."],
  ["schematic", "Schematics, always current", "Power, safety and I/O sheets. SVG, DXF and AutomationML.", "바로 갱신되는 회로도", "동력·안전·I/O 시트를 SVG, DXF, AutomationML로."],
  ["layout", "Panel layout to scale", "Drag components. Collisions and clearances are checked at once.", "실제 치수의 중판 배치", "기기를 끌어 옮기면 충돌과 이격거리를 바로 검사합니다."],
  ["verify", "Design checks", "IEC 60204-1, UL 508A and KS C IEC 60364.", "설계 검증", "IEC 60204-1, UL 508A, KS C IEC 60364 기준."],
];

const png = (buffer) => `data:image/png;base64,${buffer.toString("base64")}`;
const card = (width, height, body) => `<style>
  body { margin: 0; width: ${width}px; height: ${height}px; overflow: hidden; background: linear-gradient(135deg, #2f6bff, #1636a8 50%, #0a1640); color: #fff; font-family: Inter, "Noto Sans KR", "Noto Sans CJK KR", system-ui, sans-serif; word-break: keep-all; }
  h1 { margin: 0; line-height: 1.15; letter-spacing: -0.02em } p { margin: 0; line-height: 1.4; opacity: 0.85 }
  .shot { display: block; border-radius: 14px; box-shadow: 0 30px 80px rgb(2 6 23 / 50%) }
</style>${body}`;

async function store(browser) {
  const folder = path.join(ROOT, "dist", "store");
  const icon = `data:image/svg+xml;base64,${fs.readFileSync(path.join(ROOT, "assets", "icons", "icon.svg")).toString("base64")}`;
  const canvas = async (width, height, scale, body, name) => {
    const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: scale });
    await page.setContent(card(width, height, body));
    fs.mkdirSync(path.dirname(path.join(folder, name)), { recursive: true });
    await page.screenshot({ path: path.join(folder, name) });
    await page.close();
  };
  for (const [lang, text, project] of [["en", 1, "PRJ-USLOG03"], ["ko", 3, "PRJ-SEMI02"]]) {
    const desktop = await open(browser, DESKTOP, lang);
    const phone = await open(browser, { ...devices["Pixel 7"] }, lang);
    for (const [i, shot] of STORE.entries()) {
      const [tab, title, line] = [shot[0], shot[text], shot[text + 1]];
      const show = ["schematic", "layout"].includes(tab) ? ".drawing" : "";
      await step(desktop, project, tab, show);
      await step(phone, project, tab, show);
      const name = `${lang}_${i + 1}_${tab}.png`;
      await canvas(1440, 900, 2, `<div style="padding: 52px 120px 0"><h1 style="font-size: 50px">${title}</h1><p style="margin: 12px 0 36px; font-size: 23px">${line}</p>
        <img class="shot" width="1200" src="${png(await desktop.screenshot())}"></div>`, path.join("desktop", name));
      await canvas(540, 960, 2, `<div style="padding: 44px 40px 0"><h1 style="font-size: 36px">${title}</h1><p style="margin: 10px 0 28px; font-size: 17px">${line}</p>
        <img class="shot" width="400" style="margin: 0 auto" src="${png(await phone.screenshot())}"></div>`, path.join("android", name));
    }
    await canvas(1024, 500, 1, `<div style="display: flex; align-items: center; gap: 48px; height: 100%; padding: 0 72px"><img width="220" src="${icon}">
      <div><h1 style="font-size: 60px">PanelCraft AI</h1><p style="margin-top: 14px; font-size: 26px">${lang === "ko" ? "산업용 제어반 설계 자동화" : "Design automation for industrial control panels"}</p></div></div>`,
      path.join("android", `${lang}_feature_graphic.png`));
  }
}

(async () => {
  const browser = await chromium.launch();
  await (process.argv[2] === "store" ? store : readme)(browser);
  await browser.close();
})();
