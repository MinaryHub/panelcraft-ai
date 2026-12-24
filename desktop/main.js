/** Desktop shell: starts the bundled server on a free local port and shows its interface. */

const { app, BrowserWindow, dialog, session, shell } = require("electron");
const { autoUpdater } = require("electron-updater");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");

const START_TIMEOUT_MS = 60_000; // The first start can be slow while a virus scanner checks the files.
const WINDOWS = process.platform === "win32";

let mainWindow = null;
let server = null; // { process, url }
let quitting = false;

const logFile = () => path.join(app.getPath("logs"), "server.log");

function findFreePort() {
  return new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once("error", reject);
    probe.listen(0, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });
}

function spawnServer(port) {
  // The data belongs to the user, not to the installation, which an update replaces.
  const env = { ...process.env, PANELCRAFT_DB_PATH: path.join(app.getPath("userData"), "panelcraft.db") };
  delete env.DATABASE_URL; // for servers; other programs may have set it
  fs.mkdirSync(path.dirname(logFile()), { recursive: true });
  const log = fs.openSync(logFile(), "w");
  const options = { env, stdio: ["ignore", log, log], windowsHide: true };
  const args = ["--port", String(port)];
  if (app.isPackaged) {
    const binary = path.join(process.resourcesPath, "backend", WINDOWS ? "panelcraft-backend.exe" : "panelcraft-backend");
    return spawn(binary, args, options);
  }
  const root = path.resolve(__dirname, "..");
  env.PYTHONPATH = root;
  return spawn(WINDOWS ? "python" : "python3", [path.join(root, "packaging", "run_backend.py"), ...args], options);
}

async function startServer() {
  const url = `http://127.0.0.1:${await findFreePort()}`;
  const child = spawnServer(new URL(url).port);
  let failure = "";
  child.once("error", (err) => (failure = err.message));
  child.once("exit", (code, signal) => {
    failure ||= `The server stopped (${signal || `code ${code}`}).`;
    if (server?.process === child && !quitting) fail(failure);
  });

  const deadline = Date.now() + START_TIMEOUT_MS;
  while (!failure) {
    const answer = await fetch(`${url}/api/health`).catch(() => null);
    if (answer?.ok) return { process: child, url };
    if (Date.now() > deadline) failure = "The server did not answer in time.";
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  child.kill();
  throw new Error(failure);
}

function fail(message) {
  quitting = true;
  dialog.showErrorBox("PanelCraft AI could not continue", `${message}\n\nYour projects are kept. Details: ${logFile()}`);
  app.exit(1);
}

function openExternal(url) {
  if (/^https?:\/\//i.test(url)) shell.openExternal(url);
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 900,
    minHeight: 640,
    title: "PanelCraft AI",
    backgroundColor: "#eef1f6",
    icon: app.isPackaged ? path.join(process.resourcesPath, "icon.png") : path.join(__dirname, "..", "assets", "icons", "icon-256.png"),
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true, spellcheck: false },
  });
  mainWindow.setMenuBarVisibility(false);
  mainWindow.on("closed", () => (mainWindow = null));
  mainWindow.loadURL(server.url);
}

// Every window, the printable report included, stays on the local server. Links open in the browser.
app.on("web-contents-created", (_event, contents) => {
  const isLocal = (url) => url === "about:blank" || url.startsWith(`blob:${server?.url}/`) || url.startsWith(`${server?.url}/`);
  contents.setWindowOpenHandler(({ url }) => {
    if (isLocal(url)) return { action: "allow", overrideBrowserWindowOptions: { autoHideMenuBar: true } };
    openExternal(url);
    return { action: "deny" };
  });
  contents.on("will-navigate", (event) => {
    if (isLocal(event.url)) return;
    event.preventDefault();
    openExternal(event.url);
  });
});

function checkForUpdates() {
  // macOS only installs updates of signed apps. There the interface shows a link to the new version.
  if (!app.isPackaged || process.platform === "darwin") return;
  autoUpdater.on("error", (err) => console.error("Update check failed:", err.message)); // Offline use is normal.
  autoUpdater.on("update-downloaded", async ({ version }) => {
    if (!mainWindow) return; // It is installed when the app quits.
    const { response } = await dialog.showMessageBox(mainWindow, {
      type: "info",
      buttons: ["Restart now", "Later"],
      defaultId: 0,
      cancelId: 1,
      title: "Update ready",
      message: `PanelCraft AI ${version} is ready to install.`,
      detail: "Your projects are kept.",
    });
    if (response === 0) autoUpdater.quitAndInstall();
  });
  autoUpdater.checkForUpdates().catch(() => {});
}

// Two instances would write to the same database.
if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", () => {
    if (!mainWindow) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  });
  app.on("activate", () => server && !mainWindow && createWindow());
  app.on("window-all-closed", () => process.platform !== "darwin" && app.quit());
  app.on("before-quit", () => (quitting = true));
  app.on("quit", () => server?.process.kill());

  app.whenReady().then(async () => {
    session.defaultSession.setSpellCheckerEnabled(false); // It would download dictionaries from Google.
    try {
      server = await startServer();
    } catch (err) {
      fail(err.message);
      return;
    }
    createWindow();
    checkForUpdates();
  });
}
