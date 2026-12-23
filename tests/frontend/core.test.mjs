// Frontend unit tests (no browser needed): run with `node --test tests/frontend/*.test.mjs`
import assert from "node:assert/strict";
import test from "node:test";

// Minimal browser globals the modules touch at import/call time.
const store = new Map();
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
};
globalThis.CSS = { escape: (s) => String(s).replace(/[^a-zA-Z0-9_-]/g, (c) => `\\${c}`) };

const { DICT, t, setLang, getLang } = await import("../../frontend/js/i18n.js").catch(async () => {
  globalThis.document = { documentElement: {}, title: "", querySelectorAll: () => [] };
  return import("../../frontend/js/i18n.js");
});
globalThis.document ??= { documentElement: {}, title: "", querySelectorAll: () => [] };
const { esc, won } = await import("../../frontend/js/util.js");

test("esc() neutralises HTML in text and attributes", () => {
  assert.equal(esc(`<img src=x onerror="alert('1')">&`), "&lt;img src=x onerror=&quot;alert(&#39;1&#39;)&quot;&gt;&amp;");
  assert.equal(esc(null), "");
  assert.equal(esc(0), "0");
});

test("won() formats KRW with grouping and tolerates bad input", () => {
  assert.match(won(10463500), /^₩10[,.]463[,.]500$/);
  assert.equal(won(undefined), "₩0");
});

test("English and Korean dictionaries have the same keys and no empty strings", () => {
  const en = Object.keys(DICT.en);
  const ko = Object.keys(DICT.ko);
  assert.deepEqual(en.filter((k) => !ko.includes(k)), [], "missing in ko");
  assert.deepEqual(ko.filter((k) => !en.includes(k)), [], "missing in en");
  for (const lang of ["en", "ko"]) for (const [k, v] of Object.entries(DICT[lang])) assert.ok(String(v).trim(), `${lang}.${k} empty`);
});

test("placeholders match between languages", () => {
  const ph = (s) => [...String(s).matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
  for (const k of Object.keys(DICT.en)) assert.deepEqual(ph(DICT.ko[k]), ph(DICT.en[k]), `placeholder mismatch in ${k}`);
});

test("t() interpolates and falls back to English, then the key", () => {
  setLang("en");
  assert.equal(getLang(), "en");
  assert.equal(t("toastLoadRemoved", { tag: "CONV_01" }), "Removed CONV_01.");
  setLang("ko");
  assert.equal(t("toastLoadRemoved", { tag: "CONV_01" }), "CONV_01 삭제됨.");
  assert.equal(t("__no_such_key__"), "__no_such_key__");
  setLang("xx");
  assert.equal(getLang(), "en", "unknown language falls back to English (default)");
});
