/** PanelCraft AI Electron Main Process — Bundles Python Backend & GitHub Auto-Updater */

const { app, BrowserWindow, dialog, shell } = require("electron");
const { autoUpdater } = require("electron-updater");
const { spawn, spawnSync } = require("child_process");
const fs = require("fs");
const http = require("http");
const net = require("net");
const path = require("path");

// The first start unpacks the bundled backend and may be scanned by antivirus software.
const START_TIMEOUT_MS = 120_000;

let mainWindow = null;
let backendProc = null;
let quitting = false;

const logFile = () => path.join(app.getPath("logs"), "backend.log");

function findFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
    srv.on("error", reject);
  });
}

function startBackend(port) {
  fs.mkdirSync(path.dirname(logFile()), { recursive: true });
  const args = ["--port", String(port), "--log-file", logFile()];
  if (app.isPackaged) {
    const binName = process.platform === "win32" ? "panelcraft-backend.exe" : "panelcraft-backend";
    backendProc = spawn(path.join(process.resourcesPath, "backend", binName), args, { stdio: "ignore", windowsHide: true });
  } else {
    const repoRoot = path.resolve(__dirname, "..");
    const py = process.platform === "win32" ? "python" : "python3";
    backendProc = spawn(py, [path.join("packaging", "run_backend.py"), ...args], {
      cwd: repoRoot,
      env: { ...process.env, PYTHONPATH: repoRoot },
      stdio: "inherit",
    });
  }
}

function stopBackend() {
  const proc = backendProc;
  backendProc = null;
  if (!proc || proc.exitCode !== null) return;
  // The one-file backend runs as a child of its launcher; on Windows kill() would leave that child running.
  if (process.platform === "win32") spawnSync("taskkill", ["/pid", String(proc.pid), "/T", "/F"], { windowsHide: true });
  else proc.kill();
}

function waitForBackend(port) {
  return new Promise((resolve, reject) => {
    const deadline = Date.now() + START_TIMEOUT_MS;
    backendProc.once("error", reject);
    backendProc.once("exit", (code) => reject(new Error(`Backend stopped during start (exit code ${code})`)));
    const retry = () => {
      if (Date.now() > deadline) reject(new Error("Backend did not answer in time"));
      else setTimeout(attempt, 250);
    };
    const attempt = () => {
      http
        .get(`http://127.0.0.1:${port}/api/health`, (res) => {
          res.resume();
          if (res.statusCode === 200) resolve();
          else retry();
        })
        .on("error", retry);
    };
    attempt();
  });
}

function setupAutoUpdater() {
  if (!app.isPackaged) return;
  autoUpdater.autoDownload = true;
  autoUpdater.on("update-downloaded", (info) => {
    dialog
      .showMessageBox(mainWindow, {
        type: "info",
        buttons: ["Restart & Update", "Later"],
        title: "PanelCraft AI Update Ready",
        message: `Version ${info.version} has been downloaded. Restart now to apply the update?`,
      })
      .then((res) => {
        if (res.response === 0) autoUpdater.quitAndInstall();
      });
  });
  autoUpdater.checkForUpdatesAndNotify().catch(() => {});
}

async function createWindow() {
  const port = await findFreePort();
  const origin = `http://127.0.0.1:${port}`;
  startBackend(port);
  await waitForBackend(port);
  backendProc.once("exit", () => {
    if (quitting || !backendProc) return;
    dialog.showErrorBox("PanelCraft AI", `The calculation service stopped. Saved work is kept.\nPlease restart the app.\n\nLog: ${logFile()}`);
    app.quit();
  });

  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1024,
    minHeight: 680,
    title: "PanelCraft AI",
    icon: app.isPackaged ? path.join(process.resourcesPath, "icon.png") : path.join(__dirname, "..", "assets", "icons", "icon-512.png"),
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  // Open GitHub Issues / Discussions / external URLs in default OS browser; the app window only shows the app
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  mainWindow.webContents.on("will-navigate", (event, url) => {
    if (new URL(url).origin !== origin) event.preventDefault();
  });

  // The page objects to closing while a change is not saved; without an answer here the window would just stay open
  mainWindow.webContents.on("will-prevent-unload", (event) => {
    const choice = dialog.showMessageBoxSync(mainWindow, {
      type: "warning",
      buttons: ["저장하지 않고 닫기 (Close anyway)", "취소 (Cancel)"],
      defaultId: 1,
      cancelId: 1,
      title: "PanelCraft AI",
      message: "저장되지 않은 변경이 있습니다. (There are unsaved changes.)",
    });
    if (choice === 0) event.preventDefault();
    else quitting = false;
  });

  await mainWindow.loadURL(`${origin}/`);
  setupAutoUpdater();
}

// A second start shows the running window instead of opening the same database twice
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (!mainWindow) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  });
  app.whenReady()
    .then(createWindow)
    .catch((err) => {
      dialog.showErrorBox("PanelCraft AI could not start", `${err.message}\n\nLog: ${logFile()}`);
      app.quit();
    });
}

app.on("window-all-closed", () => app.quit());

app.on("before-quit", () => {
  quitting = true;
});
// Only when the windows are closed: until then the page may still save, or closing may be cancelled
app.on("will-quit", stopBackend);
