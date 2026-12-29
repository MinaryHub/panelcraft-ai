/** Desktop shell: starts the bundled server on this computer and shows its interface. */

const { app, BrowserWindow, dialog, Menu, nativeTheme, session, shell } = require("electron");
const { autoUpdater } = require("electron-updater");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");

const PORT = 47821; // Always the same if it is free: the language and the theme are kept for each address.
const START_TIMEOUT_MS = 90_000; // The first start can be slow while a virus scanner checks the files.
const STOP_TIMEOUT_MS = 5_000;
const MAX_LOG_BYTES = 2_000_000;
const UPDATE_CHECK_MS = 6 * 60 * 60 * 1000;
const REPOSITORY = "https://github.com/MinaryHub/panelcraft-ai";
const WINDOWS = process.platform === "win32";
const MAC = process.platform === "darwin";
const SPLASH = path.join(__dirname, "splash.html");

let mainWindow = null;
let server = null; // { process, url, ready }
let quitting = false;

const tr = (en, ko) => (app.getLocale().startsWith("ko") ? ko : en);
const logFile = () => path.join(app.getPath("logs"), "server.log");

/** On top of the main window, if there is one. */
const ask = (options) => {
  const all = { title: "PanelCraft AI", noLink: true, ...options };
  return mainWindow ? dialog.showMessageBox(mainWindow, all) : dialog.showMessageBox(all);
};

// ── Server ──────────────────────────────────────────────────────────────────

function freePort(wanted) {
  return new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once("error", (err) => (wanted ? resolve(freePort(0)) : reject(err)));
    probe.listen(wanted, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });
}

function openLog() {
  const file = logFile();
  fs.mkdirSync(path.dirname(file), { recursive: true });
  if (fs.existsSync(file) && fs.statSync(file).size > MAX_LOG_BYTES) fs.renameSync(file, file.replace(/\.log$/, ".old.log"));
  fs.appendFileSync(file, `\n${new Date().toISOString()} PanelCraft AI ${app.getVersion()}\n`);
  return fs.openSync(file, "a");
}

function spawnServer(port) {
  // The data belongs to the user, not to the installation, which an update replaces.
  const env = { ...process.env, PANELCRAFT_DB_PATH: path.join(app.getPath("userData"), "panelcraft.db") };
  delete env.DATABASE_URL; // for servers; other programs may have set it
  // The server also stops when this pipe closes, so it does not stay behind if the app crashes.
  const args = ["--port", String(port), "--exit-with-stdin"];
  const log = openLog();
  const options = { env, stdio: ["pipe", log, log], windowsHide: true };
  try {
    if (app.isPackaged) {
      const binary = path.join(process.resourcesPath, "backend", WINDOWS ? "panelcraft-backend.exe" : "panelcraft-backend");
      return spawn(binary, args, options);
    }
    const root = path.resolve(__dirname, "..");
    env.PYTHONPATH = root;
    return spawn(WINDOWS ? "python" : "python3", [path.join(root, "packaging", "run_backend.py"), ...args], options);
  } finally {
    fs.closeSync(log); // The server has its own handle.
  }
}

async function startServer() {
  const port = await freePort(PORT);
  const current = { process: spawnServer(port), url: `http://127.0.0.1:${port}`, ready: false };
  server = current;
  let failure = "";
  current.process.stdin.on("error", () => {}); // It has already stopped.
  current.process.once("error", (err) => (failure = err.message));
  current.process.once("exit", (code, signal) => {
    failure ||= tr(`The server stopped (${signal || `code ${code}`}).`, `서버가 멈췄습니다(${signal || `코드 ${code}`}).`);
    if (server !== current) return; // stopped on purpose
    server = null;
    if (current.ready) recover(failure);
  });

  const deadline = Date.now() + START_TIMEOUT_MS;
  while (!failure) {
    const answer = await fetch(`${current.url}/api/health`).catch(() => null);
    if (answer?.ok) {
      current.ready = true;
      return;
    }
    if (Date.now() > deadline) failure = tr("The server did not answer in time.", "서버가 제시간에 응답하지 않았습니다.");
    await new Promise((resolve) => setTimeout(resolve, 150));
  }
  await stopServer();
  throw new Error(failure);
}

async function stopServer() {
  const child = server?.process;
  server = null;
  if (!child?.pid || child.exitCode !== null || child.signalCode !== null) return;
  const timer = setTimeout(() => child.kill("SIGKILL"), STOP_TIMEOUT_MS);
  child.stdin.end();
  await once(child, "exit");
  clearTimeout(timer);
}

async function run() {
  try {
    await startServer();
    mainWindow?.loadURL(server.url);
  } catch (err) {
    if (!quitting) await recover(err.message);
  }
}

/** Without its server the interface cannot do anything. */
async function recover(message) {
  if (quitting) return;
  mainWindow?.loadFile(SPLASH);
  let response = 1;
  while (response === 1) {
    ({ response } = await ask({
      type: "error",
      message: tr("PanelCraft AI could not continue.", "PanelCraft AI를 계속 실행할 수 없습니다."),
      detail: `${message}\n\n${tr("Saved projects are kept.", "저장된 프로젝트는 그대로 있습니다.")}`,
      buttons: [tr("Restart", "다시 시작"), tr("Open log folder", "로그 폴더 열기"), tr("Quit", "종료")],
      defaultId: 0,
      cancelId: 2,
    }));
    if (response === 1) shell.openPath(path.dirname(logFile()));
  }
  if (response === 0) run();
  else app.quit();
}

// ── Window ──────────────────────────────────────────────────────────────────

function openExternal(url) {
  if (/^https?:\/\//i.test(url)) shell.openExternal(url);
}

function createWindow() {
  mainWindow = new BrowserWindow({
    name: "main", // needed to restore the size and position
    windowStatePersistence: true,
    width: 1440,
    height: 920,
    minWidth: 900,
    minHeight: 640,
    title: "PanelCraft AI",
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#11141c" : "#eff2f6",
    icon: app.isPackaged ? path.join(process.resourcesPath, "icon.png") : path.join(__dirname, "..", "assets", "icons", "icon-256.png"),
    autoHideMenuBar: true,
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true, spellcheck: false },
  });
  mainWindow.on("closed", () => (mainWindow = null));
  // The page objects to closing while a change is not saved. Without an answer here the window would just stay open.
  mainWindow.webContents.on("will-prevent-unload", (event) => {
    const leave = !server?.ready || dialog.showMessageBoxSync(mainWindow, {
      type: "warning",
      title: "PanelCraft AI",
      message: tr("The last change is not saved yet.", "마지막 변경이 아직 저장되지 않았습니다."),
      buttons: [tr("Close without saving", "저장하지 않고 닫기"), tr("Cancel", "취소")],
      defaultId: 1,
      cancelId: 1,
    }) === 0;
    if (leave) event.preventDefault(); // here this means: unload the page
    else quitting = false;
  });
  if (server?.ready) mainWindow.loadURL(server.url);
  else mainWindow.loadFile(SPLASH);
}

const isLocal = (url) => Boolean(server) && url.replace(/^blob:/, "").startsWith(`${server.url}/`);

// Every window, the printable report included, stays on the local server. Links open in the browser.
app.on("web-contents-created", (_event, contents) => {
  contents.setWindowOpenHandler(({ url }) => {
    if (url === "about:blank" || isLocal(url)) {
      return { action: "allow", overrideBrowserWindowOptions: { autoHideMenuBar: true } };
    }
    openExternal(url);
    return { action: "deny" };
  });
  contents.on("will-navigate", (event) => {
    if (isLocal(event.url)) return;
    event.preventDefault();
    openExternal(event.url);
  });
  contents.on("render-process-gone", async (_goneEvent, { reason }) => {
    if (quitting || reason === "clean-exit") return;
    await ask({
      type: "warning",
      message: tr("The window stopped working and will be loaded again.", "창이 멈춰서 다시 불러옵니다."),
      detail: tr("Saved projects are kept.", "저장된 프로젝트는 그대로 있습니다."),
    });
    if (!contents.isDestroyed()) contents.reload();
  });
});

function createMenu() {
  const link = (en, ko, url) => ({ label: tr(en, ko), click: () => openExternal(url) });
  const updates = { label: tr("Check for updates", "업데이트 확인"), visible: canUpdate(), click: () => checkForUpdates(true) };
  Menu.setApplicationMenu(
    Menu.buildFromTemplate([
      ...(MAC ? [{ role: "appMenu" }] : []),
      {
        label: tr("&File", "파일(&F)"),
        submenu: [
          { label: tr("Open data folder", "데이터 폴더 열기"), click: () => shell.openPath(app.getPath("userData")) },
          { label: tr("Open log folder", "로그 폴더 열기"), click: () => shell.openPath(path.dirname(logFile())) },
          { type: "separator" },
          MAC ? { role: "close" } : { role: "quit", label: tr("E&xit", "끝내기(&X)") },
        ],
      },
      { role: "editMenu", label: tr("&Edit", "편집(&E)") },
      {
        label: tr("&View", "보기(&V)"),
        submenu: [
          { role: "reload", label: tr("Reload", "새로 고침") },
          { type: "separator" },
          { role: "zoomIn", label: tr("Zoom in", "확대") },
          { role: "zoomOut", label: tr("Zoom out", "축소") },
          { role: "resetZoom", label: tr("Actual size", "원래 크기") },
          { type: "separator" },
          { role: "togglefullscreen", label: tr("Full screen", "전체 화면") },
        ],
      },
      { role: "windowMenu", label: tr("&Window", "창(&W)") },
      {
        role: "help",
        label: tr("&Help", "도움말(&H)"),
        submenu: [
          link("User guide", "사용 설명서", `${REPOSITORY}/blob/main/docs/USER_GUIDE.md`),
          link("What is new", "변경 내용", `${REPOSITORY}/releases`),
          link("Report a problem", "문제 알리기", `${REPOSITORY}/issues/new/choose`),
          { type: "separator" },
          updates,
          { label: tr("About PanelCraft AI", "PanelCraft AI 정보"), click: showAbout },
        ],
      },
    ]),
  );
}

function showAbout() {
  ask({
    message: `PanelCraft AI ${app.getVersion()}`,
    detail: [
      `${tr("Data", "데이터")}: ${path.join(app.getPath("userData"), "panelcraft.db")}`,
      `${tr("Log", "로그")}: ${logFile()}`,
      `Electron ${process.versions.electron}, ${process.platform} ${process.arch}`,
    ].join("\n"),
  });
}

// ── Updates ─────────────────────────────────────────────────────────────────

/** macOS only installs updates of signed apps, and the package manager updates a .deb. There the interface shows a link. */
function canUpdate() {
  return app.isPackaged && !MAC && !process.env.PORTABLE_EXECUTABLE_DIR && (WINDOWS || Boolean(process.env.APPIMAGE));
}

async function checkForUpdates(byHand = false) {
  try {
    const result = await autoUpdater.checkForUpdates();
    if (byHand && !result?.isUpdateAvailable) ask({ message: tr("This is the latest version.", "최신 버전입니다.") });
  } catch (err) {
    console.error("Update check failed:", err.message); // Offline use is normal.
    if (byHand) ask({ type: "warning", message: tr("The update check failed.", "업데이트를 확인하지 못했습니다."), detail: err.message.slice(0, 500) });
  }
}

function watchForUpdates() {
  if (!canUpdate()) return;
  autoUpdater.on("error", () => {}); // reported by checkForUpdates
  autoUpdater.on("update-downloaded", async ({ version }) => {
    if (!mainWindow) return; // It is installed when the app quits.
    const { response } = await ask({
      message: tr(`PanelCraft AI ${version} is ready to install.`, `PanelCraft AI ${version}을 설치할 수 있습니다.`),
      detail: tr("Your projects are kept.", "프로젝트는 그대로 있습니다."),
      buttons: [tr("Restart now", "지금 다시 시작"), tr("Later", "나중에")],
      defaultId: 0,
      cancelId: 1,
    });
    if (response !== 0) return;
    quitting = true;
    await stopServer(); // The installer cannot replace the files of a running program.
    autoUpdater.quitAndInstall();
  });
  checkForUpdates();
  setInterval(checkForUpdates, UPDATE_CHECK_MS);
}

// ── Start and stop ──────────────────────────────────────────────────────────

// Two instances would write to the same database.
if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", () => {
    if (!mainWindow) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  });
  app.on("activate", () => app.isReady() && !mainWindow && createWindow());
  app.on("window-all-closed", () => !MAC && app.quit());
  app.on("before-quit", () => (quitting = true));
  app.on("will-quit", async (event) => {
    if (!server) return;
    event.preventDefault();
    await stopServer();
    app.quit();
  });

  app.whenReady().then(async () => {
    const page = session.defaultSession;
    page.setSpellCheckerLanguages([]); // It would download dictionaries from Google.
    page.setSpellCheckerEnabled(false);
    // The interface copies code to the clipboard and needs nothing else.
    page.setPermissionRequestHandler((_contents, permission, answer) => answer(permission === "clipboard-sanitized-write"));
    page.setPermissionCheckHandler((_contents, permission) => permission === "clipboard-sanitized-write");
    createMenu();
    createWindow();
    await run();
    watchForUpdates();
  });
}
