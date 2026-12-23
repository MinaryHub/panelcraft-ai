/**
 * File downloads that also work inside the Android app.
 *
 * Browsers and the desktop app save files natively (link navigation / <a download>).
 * The Capacitor WebView does not: navigating to a download URL or a blob: URL does
 * nothing. Inside the app shell we therefore fetch the file, write it with the
 * @capacitor/filesystem plugin and hand it to the OS share sheet (@capacitor/share),
 * from where the user can keep it in Files/Drive, mail it, or open it in another app.
 */

import { getApiBase, isNativeShell } from "./api.js";
import { getLang, t } from "./i18n.js";

const APP_FOLDER = "PanelCraft AI";
let toast = () => {};

function plugin(name) {
  const cap = globalThis.Capacitor;
  if (!cap) return null;
  try {
    if (typeof cap.registerPlugin === "function") return cap.registerPlugin(name);
  } catch {
    // fall through to the legacy proxy
  }
  return cap.Plugins?.[name] || null;
}

/** File name from a Content-Disposition header (RFC 6266 filename* first). */
export function filenameFromDisposition(header, fallback = "download") {
  const h = String(header || "");
  const star = /filename\*\s*=\s*([^']*)'[^']*'([^;]+)/i.exec(h);
  if (star) {
    try {
      return sanitizeName(decodeURIComponent(star[2].trim().replace(/^"|"$/g, "")));
    } catch {
      // malformed encoding — try the plain parameter
    }
  }
  const plain = /filename\s*=\s*("([^"]*)"|[^;]+)/i.exec(h);
  if (plain) return sanitizeName((plain[2] ?? plain[1]).trim());
  return sanitizeName(fallback);
}

export function sanitizeName(name) {
  const cleaned = String(name || "")
    .replace(/[\u0000-\u001f\u007f]/g, "")
    .replace(/[\\/:*?"<>|]+/g, "_")
    .replace(/^\.+/, "")
    .trim()
    .slice(0, 180);
  return cleaned || "download";
}

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(reader.error || new Error("read failed"));
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] || "");
    reader.readAsDataURL(blob);
  });
}

async function shareFile(uri, filename) {
  const Share = plugin("Share");
  if (!Share?.share) throw new Error("share unavailable");
  await Share.share({ title: filename, files: [uri], dialogTitle: t("fileShareTitle") });
}

/** Save a Blob as a file: native download in browsers, storage + share sheet in the app. */
export async function saveBlob(blob, filename) {
  const name = sanitizeName(filename);
  if (!isNativeShell()) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return;
  }
  const Filesystem = plugin("Filesystem");
  if (!Filesystem?.writeFile) {
    toast(t("fileSaveUnavailable"), "error");
    return;
  }
  const data = await blobToBase64(blob);
  try {
    // Keep a copy the user can find again: Documents/PanelCraft AI/<file>
    const res = await Filesystem.writeFile({ path: `${APP_FOLDER}/${name}`, data, directory: "DOCUMENTS", recursive: true });
    toast(t("fileSavedTo", { path: `Documents/${APP_FOLDER}/${name}` }), {
      type: "success",
      actionLabel: t("fileShare"),
      onAction: () => shareFile(res.uri, name).catch((err) => toast(err.message, "error")),
      duration: 8000,
    });
  } catch {
    // No access to shared Documents (older Android / policy): use app cache and let the
    // user pick where the file goes right away.
    const res = await Filesystem.writeFile({ path: name, data, directory: "CACHE" });
    await shareFile(res.uri, name);
  }
}

/** Download a server export/template URL. */
export async function downloadUrl(url, { fallbackName = "export", newTab = false } = {}) {
  if (!isNativeShell()) {
    if (newTab) window.open(url, "_blank", "noopener");
    else window.location.href = url;
    return;
  }
  toast(t("fileDownloading"));
  const res = await fetch(url, { headers: { "X-Lang": getLang() } });
  if (!res.ok) {
    let detail = "";
    try {
      detail = (await res.json()).detail || "";
    } catch {
      // not JSON
    }
    throw new Error(`(${res.status}) ${detail || t("fileDownloadFailed")}`);
  }
  const name = filenameFromDisposition(res.headers.get("Content-Disposition"), fallbackName);
  await saveBlob(await res.blob(), name);
}

function isServerFileLink(a) {
  const href = a.getAttribute("href") || "";
  if (!href || href.startsWith("#")) return false;
  let u;
  try {
    u = new URL(href, getApiBase() || location.href);
  } catch {
    return false;
  }
  return /\/api\/(projects\/[^/]+\/export\/|templates\/)/.test(u.pathname);
}

/**
 * In the app shell, route every export/template link (they are plain <a href> all over
 * the views) through downloadUrl(). Outside the shell nothing changes.
 */
export function installFileHandling({ showToast }) {
  toast = showToast || toast;
  if (!isNativeShell()) return;
  document.addEventListener(
    "click",
    (e) => {
      const a = e.target.closest?.("a[href]");
      if (!a || !isServerFileLink(a) || e.defaultPrevented) return;
      e.preventDefault();
      const fallback = new URL(a.href).pathname.split("/").pop() || "export";
      downloadUrl(a.href, { fallbackName: fallback }).catch((err) => toast(err.message, "error"));
    },
    true
  );
}
