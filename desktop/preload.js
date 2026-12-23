/**
 * Preload for the sandboxed main window. Exposes read-only facts about the desktop shell;
 * no Node APIs and no IPC channels reach the page.
 */
const { contextBridge } = require("electron");

function argValue(name) {
  const prefix = `--${name}=`;
  const hit = process.argv.find((a) => a.startsWith(prefix));
  return hit ? hit.slice(prefix.length) : "";
}

contextBridge.exposeInMainWorld(
  "panelcraftDesktop",
  Object.freeze({
    platform: process.platform,
    arch: process.arch,
    isDesktop: true,
    version: argValue("panelcraft-version"),
  })
);
