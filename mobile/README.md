# PanelCraft AI — Android (Capacitor)

`capacitor.config.json` packages the web UI in `../frontend` into an Android app.

## Requirements (Capacitor 9)

| Tool | Version |
|---|---|
| Node.js | 24 or newer (`@capacitor/cli` 9 refuses older) |
| JDK | 21 |
| Android SDK | platform 37 (compile/target), build tools via Android Studio or `sdkmanager`; devices from Android 8.0 (API 26) |
| Gradle / AGP | 9.8 / 9.4 — supplied by the generated Gradle wrapper |

```bash
cd mobile
npm ci                      # exact versions from package-lock.json
npx cap add android         # first time only (android/ is generated, not committed)
npm run android:apk         # or android:aab
```

**Upgrading from an older checkout:** `android/` created with Capacitor 6 does not build with
Capacitor 9. Delete it and generate it again: `rm -rf android && npx cap add android`.

## Security settings (why they are set this way)

| Setting | Value | Reason |
|---|---|---|
| `server.androidScheme` | `https` | The UI runs on a secure origin (`https://localhost`), so `crypto`, clipboard and service-worker APIs behave as in the browser. |
| `server.cleartext` | `false` | No plain-HTTP traffic. The app has no login, so its API must never be reached over an unencrypted network. |
| `android.allowMixedContent` | `false` | An HTTPS page may not load HTTP scripts/API calls. |
| `loggingBehavior` | `debug` | Capacitor bridge logging only in debug builds, never in release builds. |
| `plugins.SystemBars` | `insetsHandling: native`, `initialViewportFitValueHint: cover` | Android 15+ draws apps edge-to-edge. The UI declares `viewport-fit=cover` and pads the top bar, toasts and sheets with `env(safe-area-inset-*)`, so nothing sits under the status or navigation bar; the hint avoids a layout jump at start. |

**Backend.** The Android app bundles only the UI; the engine runs on a PanelCraft AI server you
operate (Docker stack or a desktop install reachable on your network). On first launch the app
asks for the server address (*Tools → Server connection* to change it later) and checks it via
`/api/health`. The server must:

- be served over **HTTPS** (cleartext is disabled), ideally behind an authenticating reverse proxy;
- allow the app's origin: `PANELCRAFT_ALLOWED_ORIGINS=https://localhost`;
- allow its public name: `PANELCRAFT_ALLOWED_HOSTS=panelcraft.example.com`.

Only for a lab build against a trusted LAN server over plain HTTP, temporarily set
`server.cleartext` to `true` — never ship such a build.

**File exports.** The Android WebView cannot save downloads by itself, so the app routes every
export, template and backup through `frontend/js/files.js`:

1. the file is fetched from the server (original file name from `Content-Disposition`, UTF-8 safe);
2. it is written with `@capacitor/filesystem` to **Documents/PanelCraft AI/** and a toast offers
   **Share** (Files, Drive, mail, other apps) via `@capacitor/share`;
3. where shared Documents is not writable (Android 9 and older without storage permission,
   Android 10 scoped storage), the file goes to the app cache and the share sheet opens
   immediately so the user picks the destination.

No extra Android permissions are required. Both plugins are listed in `package.json`;
`npx cap sync android` registers them.

## Backups

`npx cap add android` generates `android/` (not committed). Its manifest has
`android:allowBackup="true"`; the app stores only UI preferences locally (language, theme),
so Android Auto Backup is harmless. If you later keep project data on the device, add
`android:dataExtractionRules` / `android:fullBackupContent` rules or set `allowBackup` to `false`.

## Build

```bash
npm install
npx cap add android        # first time only
npm run assets             # icons & splash from resources/
npm run android:apk        # or android:aab for Google Play
```

Release signing in CI uses the `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`,
`ANDROID_KEY_ALIAS` and `ANDROID_KEY_PASSWORD` repository secrets (see
`.github/workflows/release.yml`); without them CI builds a debug-signed APK for testing.
