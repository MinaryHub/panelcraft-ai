/** Changes the Android project that Capacitor generates from its template. Runs as part of "android:add". */

const fs = require("node:fs");
const path = require("node:path");

const app = path.join(__dirname, "android", "app");

function replace(file, pattern, text) {
  const source = fs.readFileSync(file, "utf8");
  if (!pattern.test(source)) throw new Error(`${pattern} was not found in ${file}. Has the template changed?`);
  fs.writeFileSync(file, source.replace(pattern, text));
}

const { version } = require("./package.json");
const [major, minor, patch] = version.split(/[.-]/).map(Number);
const gradle = path.join(app, "build.gradle");
replace(gradle, /versionName "[^"]*"/, `versionName "${version}"`);
// Android only installs an update with a higher number.
replace(gradle, /versionCode \d+/, `versionCode ${major * 10_000 + minor * 100 + patch}`);

// The app keeps the session of the user, which does not belong in a cloud backup.
replace(path.join(app, "src", "main", "AndroidManifest.xml"), /android:allowBackup="true"/, 'android:allowBackup="false"');
