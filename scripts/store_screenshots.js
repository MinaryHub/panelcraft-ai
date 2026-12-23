#!/usr/bin/env node
/**
 * Capture app screenshots and compose app-store listing images.
 *
 *   PANELCRAFT_DB_PATH=/tmp/shots.db uvicorn backend.main:app --port 8811 &
 *   node scripts/store_screenshots.js http://localhost:8811
 *
 * Outputs (relative to repo root):
 *   screenshots/0X_*.png                         raw 2880×1800 captures used by README
 *   screenshots/store/desktop/{en,ko}/NN_*.png    2880×1800 framed (Mac App Store / Microsoft Store)
 *   screenshots/store/android/{en,ko}/NN_*.png    1080×1920 framed phone shots (Google Play)
 *   screenshots/store/feature_graphic_{en,ko}.png 1024×500 Google Play feature graphic
 *
 * Use a fresh database so the shots show the seeded demo projects.
 */
const { chromium, devices } = require("playwright");
const fs = require("fs");
const path = require("path");

const BASE = process.argv[2] || "http://localhost:8811";
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "screenshots");
const RAW = path.join(OUT, "store", "_raw");
const ICON = "data:image/svg+xml;base64," + fs.readFileSync(path.join(ROOT, "assets", "icons", "icon.svg")).toString("base64");
const APP_NAME = "PanelCraft AI";

const mk = (p) => fs.mkdirSync(p, { recursive: true });
const dataUrl = (file) => "data:image/png;base64," + fs.readFileSync(file).toString("base64");
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

const SHOTS = [
  {
    id: "01_specs_load_schedule",
    tab: "loads",
    en: ["Specs in. Everything out.", "One load list drives sizing, BOM, PLC I/O, schematics and panel layout — always in sync."],
    ko: ["사양 한 번 입력으로 설계 완성", "부하 리스트 하나로 용량·BOM·PLC I/O·회로도·중판 배치까지 자동 동기화"],
  },
  {
    id: "02_sizing_bom",
    tab: "bom",
    en: ["Deterministic sizing, live BOM", "IEC 60909 short-circuit, selectivity and IEC 60890 thermal — swap vendors instantly."],
    ko: ["결정론적 용량 계산 · 실시간 BOM", "IEC 60909 단락·보호협조, IEC 60890 열해석 — 벤더 전환 즉시 반영"],
  },
  {
    id: "03_plc_io_interlock",
    tab: "io",
    en: ["PLC I/O & interlocks, generated", "Rack layout, address table and IEC 61131-3 ST from plain-language rules."],
    ko: ["PLC I/O · 인터록 자동 생성", "랙 구성, I/O 주소표, 자연어 요구사항 → IEC 61131-3 ST 코드"],
  },
  {
    id: "04_schematics",
    tab: "schematic",
    en: ["Multi-sheet IEC 61082 schematics", "Click any symbol to inspect its data. Export DXF, SVG and EPLAN AML."],
    ko: ["IEC 61082 다중 시트 회로도", "심볼을 클릭해 사양 확인 · DXF / SVG / EPLAN AML 내보내기"],
  },
  {
    id: "05_panel_layout",
    tab: "layout",
    en: ["Drag-and-drop panel layout", "10 mm snap, live collision and thermal checks, wire length straight into the BOM."],
    ko: ["드래그 앤 드롭 중판 배치", "10mm 스냅, 실시간 충돌·방열 검사, 배선 길이 BOM 자동 반영"],
  },
  {
    id: "06_verification",
    tab: "verify",
    en: ["Verified before it ships", "Deterministic ERC/DRC rules plus AI review, with clear recommendations."],
    ko: ["출도 전 자동 검증", "결정론적 ERC/DRC 룰 + AI 리뷰, 명확한 조치 권고"],
  },
];

async function prepareView(page, tab, { phone = false } = {}) {
  await page.goto(`${BASE}/#${tab}`, { waitUntil: "networkidle" });
  await page.waitForSelector("#viewContainer .panel", { timeout: 20000 });
  // Drawings load on demand after the view renders.
  if (tab === "schematic") await page.waitForSelector("#schematicStage svg", { timeout: 20000 });
  if (tab === "layout") await page.waitForSelector("#layoutStage svg", { timeout: 20000 });
  await wait(600);
  if (tab === "io") {
    await page.click("[data-il-preset]");
    await page.click("#btnGenInterlock");
    await page.waitForSelector("#interlockOutput:not([hidden])", { timeout: 20000 });
    await wait(400);
    if (!phone) {
      await page.evaluate(() => {
        const el = document.querySelector("#interlockOutput").closest(".panel");
        window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - 128 });
      });
    }
  }
  if (tab === "schematic") {
    await page.evaluate(() => {
      const dev = document.querySelector(".sch-device");
      dev?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
  }
  if (phone) {
    // Topbar is static on phones: scroll so the sticky step nav sits at the top.
    await page.evaluate(() => {
      const nav = document.querySelector(".sidebar");
      window.scrollTo({ top: nav.getBoundingClientRect().top + window.scrollY });
    });
    if (tab === "io") {
      await page.evaluate(() => {
        const el = document.querySelector("#interlockOutput");
        window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - 140 });
      });
    }
  }
  await page.evaluate(() => {
    document.querySelectorAll(".toast").forEach((t) => (t.hidden = true));
    document.activeElement?.blur();
  });
  await wait(300);
}

async function captureRaw(browser) {
  mk(RAW);
  for (const lang of ["en", "ko"]) {
    // Desktop 1440×900 @2x → 2880×1800
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
    await ctx.addInitScript((l) => (localStorage.setItem("panelcraft_lang", l), localStorage.setItem("panelcraft_welcomed", "1")), lang);
    const page = await ctx.newPage();
    for (const s of SHOTS) {
      await prepareView(page, s.tab);
      await page.screenshot({ path: path.join(RAW, `desktop_${lang}_${s.id}.png`) });
    }
    await ctx.close();

    // Phone (Pixel 7 emulation)
    const pctx = await browser.newContext({ ...devices["Pixel 7"] });
    await pctx.addInitScript((l) => (localStorage.setItem("panelcraft_lang", l), localStorage.setItem("panelcraft_welcomed", "1")), lang);
    const ppage = await pctx.newPage();
    for (const s of SHOTS) {
      await prepareView(ppage, s.tab, { phone: true });
      await ppage.screenshot({ path: path.join(RAW, `phone_${lang}_${s.id}.png`) });
    }
    await pctx.close();
  }
}

/** README / docs raw captures (same names as before so README links keep working). */
async function captureReadme(browser) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  await ctx.addInitScript(() => (localStorage.setItem("panelcraft_lang", "en"), localStorage.setItem("panelcraft_welcomed", "1")));
  const page = await ctx.newPage();
  const shot = (name) => page.screenshot({ path: path.join(OUT, name) });

  await prepareView(page, "loads");
  await shot("01_specs_and_import_en.png");
  await prepareView(page, "bom");
  await shot("02_sizing_and_bom_en.png");
  await prepareView(page, "io");
  await shot("03_plc_io_and_interlock_en.png");
  await prepareView(page, "schematic");
  await shot("04_schematics_iec61082_en.png");
  await prepareView(page, "layout");
  await page.evaluate(() => window.scrollTo({ top: 220 }));
  await shot("05_mounting_plate_2d_layout_en.png");
  await page.click("#btnModeThermal");
  await page.waitForSelector("#layoutStage svg", { timeout: 20000 });
  await wait(500);
  await page.evaluate(() => window.scrollTo({ top: 220 }));
  await shot("06_mounting_plate_thermal_heatmap_en.png");

  await prepareView(page, "loads");
  await page.click("#btnToolsMenu");
  await page.click("#lnkOpenMcp");
  await page.waitForSelector("#mcpModal:not([hidden])");
  await page.click("#btnRunMcpTool");
  await wait(1500);
  await shot("09_mcp_server_playground_en.png");
  await page.keyboard.press("Escape");
  await ctx.close();

  const kctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  await kctx.addInitScript(() => (localStorage.setItem("panelcraft_lang", "ko"), localStorage.setItem("panelcraft_welcomed", "1")));
  const kpage = await kctx.newPage();
  await prepareView(kpage, "bom");
  await kpage.click("#btnOpenUpdate");
  await kpage.waitForSelector("#updateModal:not([hidden])");
  await wait(600);
  await kpage.screenshot({ path: path.join(OUT, "07_korean_ui_and_updater_ko.png") });
  await kctx.close();
}

const FONT = `font-family: "Pretendard", "Noto Sans KR", "Inter", -apple-system, "Segoe UI", sans-serif;`;
const BG = `background:
  radial-gradient(1200px 700px at 12% -10%, rgba(255,255,255,0.18), transparent 60%),
  radial-gradient(900px 600px at 110% 110%, rgba(125,249,227,0.16), transparent 60%),
  linear-gradient(135deg, #2F6BFF 0%, #1636A8 48%, #0A1640 100%);`;

function desktopFrameHtml(shotUrl, [title, sub]) {
  return `<!doctype html><html><head><meta charset="utf-8"><style>
    *{box-sizing:border-box} html,body{margin:0;width:1440px;height:900px;overflow:hidden;${FONT}${BG}color:#fff}
    .brand{position:absolute;left:72px;top:54px;display:flex;align-items:center;gap:12px;font-weight:700;font-size:20px;opacity:.95}
    .brand img{width:40px;height:40px}
    h1{position:absolute;left:72px;right:72px;top:118px;margin:0;font-size:52px;line-height:1.1;letter-spacing:-0.02em;font-weight:800}
    p{position:absolute;left:72px;right:300px;top:190px;margin:0;font-size:22px;line-height:1.45;color:rgba(255,255,255,.82)}
    .win{position:absolute;left:150px;right:150px;top:286px;height:700px;border-radius:16px;overflow:hidden;
      background:#fff;box-shadow:0 40px 90px rgba(2,6,23,.55),0 0 0 1px rgba(255,255,255,.15)}
    .bar{height:34px;background:#eef1f6;display:flex;align-items:center;gap:8px;padding:0 14px;border-bottom:1px solid #dde3ec}
    .bar i{width:12px;height:12px;border-radius:50%;display:block}
    .win img.shot{display:block;width:100%}
  </style></head><body>
    <div class="brand"><img src="${ICON}">${APP_NAME}</div>
    <h1>${title}</h1><p>${sub}</p>
    <div class="win"><div class="bar"><i style="background:#ff5f57"></i><i style="background:#febc2e"></i><i style="background:#28c840"></i></div>
      <img class="shot" src="${shotUrl}"></div>
  </body></html>`;
}

function phoneFrameHtml(shotUrl, [title, sub]) {
  return `<!doctype html><html><head><meta charset="utf-8"><style>
    *{box-sizing:border-box} html,body{margin:0;width:360px;height:640px;overflow:hidden;${FONT}${BG}color:#fff}
    .head{position:absolute;left:24px;right:24px;top:0;height:156px;display:flex;flex-direction:column;justify-content:center;text-align:center}
    h1{margin:0;font-size:23px;line-height:1.15;letter-spacing:-0.02em;font-weight:800}
    p{margin:10px 4px 0;font-size:12.5px;line-height:1.45;color:rgba(255,255,255,.82)}
    .phone{position:absolute;left:50%;transform:translateX(-50%);top:160px;width:250px;height:556px;border-radius:36px;padding:9px;
      background:#0b1020;box-shadow:0 30px 60px rgba(2,6,23,.6),0 0 0 1.5px rgba(255,255,255,.18)}
    .screen{width:100%;height:100%;border-radius:28px;overflow:hidden;background:#f3f5f9;position:relative}
    .screen img{display:block;width:100%}
    .notch{position:absolute;top:8px;left:50%;transform:translateX(-50%);width:10px;height:10px;border-radius:50%;background:#0b1020;z-index:2}
  </style></head><body>
    <div class="head"><h1>${title}</h1><p>${sub}</p></div>
    <div class="phone"><div class="screen"><img src="${shotUrl}"></div></div>
  </body></html>`;
}

function featureGraphicHtml(lang) {
  const t =
    lang === "ko"
      ? ["전장·제어반 설계 자동화", "사양 입력부터 BOM · PLC I/O · 회로도 · 중판 배치까지"]
      : ["Control panel design, automated", "From specs to BOM, PLC I/O, schematics and panel layout"];
  return `<!doctype html><html><head><meta charset="utf-8"><style>
    *{box-sizing:border-box} html,body{margin:0;width:1024px;height:500px;overflow:hidden;${FONT}${BG}color:#fff}
    .wrap{position:absolute;left:72px;top:0;bottom:0;display:flex;align-items:center;gap:40px}
    img{width:200px;height:200px;filter:drop-shadow(0 18px 30px rgba(2,6,23,.5))}
    .name{font-size:24px;font-weight:700;opacity:.9;margin-bottom:10px}
    h1{margin:0;font-size:46px;line-height:1.1;letter-spacing:-0.02em;font-weight:800;max-width:620px}
    p{margin:14px 0 0;font-size:20px;color:rgba(255,255,255,.82);max-width:620px}
  </style></head><body><div class="wrap"><img src="${ICON}"><div><div class="name">${APP_NAME}</div><h1>${t[0]}</h1><p>${t[1]}</p></div></div></body></html>`;
}

async function compose(browser) {
  const dctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  const dpage = await dctx.newPage();
  const pctx = await browser.newContext({ viewport: { width: 360, height: 640 }, deviceScaleFactor: 3 });
  const ppage = await pctx.newPage();
  const fctx = await browser.newContext({ viewport: { width: 1024, height: 500 }, deviceScaleFactor: 1 });
  const fpage = await fctx.newPage();

  for (const lang of ["en", "ko"]) {
    const dDir = path.join(OUT, "store", "desktop", lang);
    const aDir = path.join(OUT, "store", "android", lang);
    mk(dDir);
    mk(aDir);
    for (const s of SHOTS) {
      await dpage.setContent(desktopFrameHtml(dataUrl(path.join(RAW, `desktop_${lang}_${s.id}.png`)), s[lang]), { waitUntil: "load" });
      await dpage.screenshot({ path: path.join(dDir, `${s.id}.png`) });
      await ppage.setContent(phoneFrameHtml(dataUrl(path.join(RAW, `phone_${lang}_${s.id}.png`)), s[lang]), { waitUntil: "load" });
      await ppage.screenshot({ path: path.join(aDir, `${s.id}.png`) });
    }
    await fpage.setContent(featureGraphicHtml(lang), { waitUntil: "load" });
    await fpage.screenshot({ path: path.join(OUT, "store", `feature_graphic_${lang}.png`) });
  }
  await Promise.all([dctx.close(), pctx.close(), fctx.close()]);
}

(async () => {
  const browser = await chromium.launch();
  try {
    await captureRaw(browser);
    await captureReadme(browser);
    await compose(browser);
  } finally {
    await browser.close();
  }
  fs.rmSync(RAW, { recursive: true, force: true });
  console.log("Screenshots written to", path.relative(ROOT, OUT));
})();
