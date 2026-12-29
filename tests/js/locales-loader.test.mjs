// 前端 i18n 引导器（app/static/locales.js）的 Node 单测：目前只启用简体中文，不加载任何语言包。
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

test("简体中文是唯一启用的语种，历史保存的外语种也不再拉取语言包", () => {
  assert.match(SCRIPT, /var active = \["zh-CN"\]/);
  for (const lang of ["zh-CN", "en", "es", "ja", "de", "ar", null, "xx", ""]) {
    const h = harness({ lang });
    assert.equal(h.written.length, 0, `lang=${lang}`);
    assert.equal(h.appended.length, 0, `lang=${lang}`);
  }
});

test("disabled localStorage fails closed without throwing or loading", () => {
  const h = harness({ lang: "ja", storageThrows: true });
  assert.equal(h.written.length, 0);
  assert.equal(h.appended.length, 0);
});
