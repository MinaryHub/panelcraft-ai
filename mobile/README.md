# PanelCraft AI — Android (Capacitor)

`capacitor.config.json` packages the web UI in `../frontend` into an Android app.

## Security settings (why they are set this way)

| Setting | Value | Reason |
|---|---|---|
| `server.androidScheme` | `https` | The UI runs on a secure origin (`https://localhost`), so `crypto`, clipboard and service-worker APIs behave as in the browser. |
| `server.cleartext` | `false` | No plain-HTTP traffic. The app has no login, so its API must never be reached over an unencrypted network. |
| `android.allowMixedContent` | `false` | An HTTPS page may not load HTTP scripts/API calls. |
| `loggingBehavior` | `debug` | Capacitor bridge logging only in debug builds, never in release builds. |

**Backend.** The Android app bundles only the UI; the engine runs on a PanelCraft AI server you
operate (Docker stack or a desktop install reachable on your network). On first launch the app
asks for the server address (*Tools → Server connection* to change it later) and checks it via
`/api/health`. The server must:

- be served over **HTTPS** (cleartext is disabled), ideally behind an authenticating reverse proxy;
- allow the app's origin: `PANELCRAFT_ALLOWED_ORIGINS=https://localhost`;
- allow its public name: `PANELCRAFT_ALLOWED_HOSTS=panelcraft.example.com`.

Only for a lab build against a trusted LAN server over plain HTTP, temporarily set
`server.cleartext` to `true` — never ship such a build.

**Known limitation:** file exports open the export URL; inside the Android WebView a native
download handler (e.g. a Capacitor filesystem/share plugin) is needed for files to be saved.
Until then, use exports from the desktop or browser version.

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
