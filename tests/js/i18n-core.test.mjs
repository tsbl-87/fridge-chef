// i18n.js 内联字典/翻译/插值/内置语种切换的 Node 单测（最小 DOM 桩；不触发真实浏览器加载）。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const SCRIPT = fs.readFileSync(path.join(ROOT, "app/static/i18n.js"), "utf8");

function harness(initialLang) {
  const store = new Map();
  if (initialLang !== undefined) store.set("fridgechef_language", initialLang);
  const events = [];
  let readyCallback = null;
  const localStorage = {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: (key) => store.delete(key),
  };
  const document = {
    readyState: "loading",
    addEventListener: (type, callback) => { if (type === "DOMContentLoaded") readyCallback = callback; },
    documentElement: { lang: "", dir: "" },
    createTreeWalker: () => ({ nextNode: () => false, currentNode: null }),
    querySelectorAll: () => [],
  };
  const window = {
    localStorage,
    document,
    dispatchEvent: (event) => events.push(event),
    requestAnimationFrame: (callback) => callback(),
  };
  const context = {
    window, document, localStorage,
    NodeFilter: { SHOW_TEXT: 4, FILTER_REJECT: 2, FILTER_ACCEPT: 1 },
    CustomEvent: class { constructor(type, options) { this.type = type; this.detail = options && options.detail; } },
  };
  vm.runInContext(SCRIPT, vm.createContext(context), { filename: path.join(ROOT, "app/static/i18n.js") });
  return { i18n: window.FridgeChefI18n, store, events, document, readyCallback: () => readyCallback };
}

test("defaults to zh-CN and exposes language codes/dictionaries", () => {
  const h = harness(undefined);
  assert.equal(h.i18n.getLanguage(), "zh-CN");
  assert.equal(h.i18n.t("登录"), "登录");
  assert.ok(h.i18n.languageCodes.includes("en") && h.i18n.languageCodes.includes("ja"));
  assert.equal(typeof h.i18n.dictionaries.en, "object");
});

test("translates inline en/es dictionaries and interpolates only known params", () => {
  assert.equal(harness("en").i18n.t("登录"), "Log in");
  assert.equal(harness("en").i18n.t("{days} 天", { days: 3 }), "3 days");
  assert.equal(harness("en").i18n.t("{days} 天", {}), "{days} days");
  assert.equal(harness("en").i18n.t("{days} 天"), "{days} days");
  const es = harness("es").i18n.t("FridgeChef 健康饮食管家");
  assert.ok(es.length > 0 && es !== "FridgeChef 健康饮食管家" && es !== "FridgeChef Diet & Health Assistant");
  assert.equal(harness("en").i18n.t("没有这条翻译的句子"), "没有这条翻译的句子");
});

test("setLanguage stores built-in languages, applies lang/dir and dispatches event", async () => {
  const h = harness("zh-CN");
  await h.i18n.setLanguage("en");
  assert.equal(h.store.get("fridgechef_language"), "en");
  assert.equal(h.document.documentElement.lang, "en");
  assert.equal(h.document.documentElement.dir, "ltr");
  assert.equal(h.i18n.t("登录"), "Log in");
  assert.equal(h.events.at(-1).type, "fridgechef:languagechanged");
  assert.equal(h.events.at(-1).detail.language, "en");
  await h.i18n.setLanguage("xx-not-a-language");
  assert.equal(h.store.get("fridgechef_language"), "zh-CN");
  assert.equal(h.i18n.getLanguage(), "zh-CN");
  assert.equal(h.i18n.t("登录"), "登录");
});
