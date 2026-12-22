// 前端 i18n 引导器（app/static/locales.js）的 Node 单测：只加载当前保存语种，不加载全量语言包。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const SCRIPT = fs.readFileSync(path.join(ROOT, "app/static/locales.js"), "utf8");

function harness({ lang = null, readyState = "loading", storageThrows = false } = {}) {
  const written = [];
  const appended = [];
  const localStorage = {
    getItem(key) {
      if (storageThrows) throw new Error("storage disabled");
      return key === "fridgechef_language" ? lang : null;
    },
  };
  const document = {
    readyState,
    write: (value) => written.push(value),
    createElement: () => ({}),
    head: { appendChild: (node) => appended.push(node) },
  };
  const context = { window: { localStorage }, document };
  vm.runInContext(SCRIPT, vm.createContext(context), { filename: path.join(ROOT, "app/static/locales.js") });
  return { written, appended, window: context.window };
}

test("ja with parser loading writes only the ja chunk synchronously", () => {
  const h = harness({ lang: "ja" });
  assert.equal(h.written.length, 1);
  assert.match(h.written[0], /\/static\/locales\/ja\.js/);
  assert.equal(h.appended.length, 0);
  assert.deepEqual(Object.keys(h.window.FridgeChefLocales), []);
});

test("built-in languages and missing/invalid choices load no extra chunk", () => {
  for (const lang of ["zh-CN", "en", "es", null, "xx", ""]) {
    const h = harness({ lang });
    assert.equal(h.written.length, 0, `lang=${lang}`);
    assert.equal(h.appended.length, 0, `lang=${lang}`);
  }
});

test("non-loading document appends the chunk instead of document.write", () => {
  const h = harness({ lang: "de", readyState: "interactive" });
  assert.equal(h.written.length, 0);
  assert.equal(h.appended.length, 1);
  assert.equal(h.appended[0].src, "/static/locales/de.js");
});

test("disabled localStorage fails closed without throwing or loading", () => {
  const h = harness({ lang: "ja", storageThrows: true });
  assert.equal(h.written.length, 0);
  assert.equal(h.appended.length, 0);
});
