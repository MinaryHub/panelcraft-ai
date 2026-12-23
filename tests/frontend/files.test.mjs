// Download helpers used by the Android app (no browser needed).
import assert from "node:assert/strict";
import test from "node:test";

const store = new Map();
globalThis.localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) };
globalThis.document ??= { documentElement: {}, title: "", querySelectorAll: () => [] };

const { filenameFromDisposition, sanitizeName } = await import("../../frontend/js/files.js");

test("RFC 6266 filename* (UTF-8, Korean) wins over the ASCII fallback", () => {
  const h = `attachment; filename="PRJ-_BOM.csv"; filename*=UTF-8''PRJ-%ED%95%9C%EA%B8%80_BOM.csv`;
  assert.equal(filenameFromDisposition(h), "PRJ-한글_BOM.csv");
});

test("plain quoted and unquoted filename", () => {
  assert.equal(filenameFromDisposition('attachment; filename="PRJ-BAT01_EPLAN.aml"'), "PRJ-BAT01_EPLAN.aml");
  assert.equal(filenameFromDisposition("attachment; filename=pkg.zip"), "pkg.zip");
});

test("missing or malformed header falls back", () => {
  assert.equal(filenameFromDisposition(null, "PRJ_bom_csv"), "PRJ_bom_csv");
  assert.equal(filenameFromDisposition("inline", "x.st"), "x.st");
  assert.equal(filenameFromDisposition("attachment; filename*=UTF-8''%E0%A4%A", "fb.txt"), "fb.txt");
});

test("sanitizeName strips path traversal, separators and control characters", () => {
  assert.equal(sanitizeName("../../etc/passwd"), "_.._etc_passwd");
  assert.ok(!sanitizeName("a/b\\c:d*e?f").match(/[\\/:*?]/));
  assert.equal(sanitizeName("..hidden"), "hidden");
  assert.equal(sanitizeName("\u0000\u0007"), "download");
  assert.ok(sanitizeName("x".repeat(500)).length <= 180);
});
