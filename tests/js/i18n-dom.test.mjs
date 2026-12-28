// i18n.js 运行时路径的 Node 单测：用最小假 DOM 覆盖懒加载语种、文本/属性翻译、
// 观察器合并刷新、DOMContentLoaded 启动与失败回退。不启动真实浏览器。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const SCRIPT = fs.readFileSync(path.join(ROOT, "app/static/i18n.js"), "utf8");

class FakeElement {
  constructor(tagName, attrs = {}) {
    this.tagName = tagName.toUpperCase();
    this.attrs = new Map(Object.entries(attrs).map(([name, value]) => [name, String(value)]));
  }

  getAttribute(name) {
    return this.attrs.has(name) ? this.attrs.get(name) : null;
  }

  setAttribute(name, value) {
    this.attrs.set(name, String(value));
  }
}

class FakeText {
  constructor(nodeValue, parentElement) {
    this.nodeValue = nodeValue;
    this.parentElement = parentElement;
  }
}

function text(value, tagName = "P", parentElement) {
  return new FakeText(value, parentElement === undefined ? new FakeElement(tagName) : parentElement);
}

function harness({
  savedLang,
  readyState = "complete",
  textNodes = [],
  attrElements = [],
  locales = {},
  withHead = true,
} = {}) {
  const store = new Map();
  if (savedLang !== undefined) store.set("fridgechef_language", savedLang);
  const events = [];
  const frames = [];
  const readyListeners = [];
  const appended = [];
  const created = [];
  const observers = [];

  class FakeMutationObserver {
    constructor(callback) {
      this.callback = callback;
      this.target = null;
      this.options = null;
      observers.push(this);
    }

    observe(target, options) {
      this.target = target;
      this.options = options;
    }

    trigger() {
      this.callback([], this);
    }
  }

  const localStorage = {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: (key) => store.delete(key),
  };

  const documentElement = new FakeElement("HTML");
  documentElement.lang = "";
  documentElement.dir = "";
  documentElement.appendChild = (node) => {
    appended.push(node);
    return node;
  };

  const head = withHead ? { appendChild: (node) => { appended.push(node); return node; } } : null;
  const document = {
    readyState,
    documentElement,
    head,
    addEventListener(type, callback, options) {
      if (type === "DOMContentLoaded") readyListeners.push({ callback, options });
    },
    createElement(tagName) {
      const node = { tagName: String(tagName).toUpperCase(), src: "", async: false, onload: null, onerror: null };
      created.push(node);
      return node;
    },
    createTreeWalker(root, what, filter) {
      let index = -1;
      let current = null;
      return {
        get currentNode() { return current; },
        nextNode() {
          while (++index < textNodes.length) {
            const node = textNodes[index];
            const verdict = filter.acceptNode(node);
            if (verdict === 1) {
              current = node;
              return true;
            }
            if (verdict === 2) continue;
          }
          current = null;
          return false;
        },
      };
    },
    querySelectorAll: () => attrElements,
  };

  const window = {
    localStorage,
    document,
    FridgeChefLocales: { ...locales },
    dispatchEvent: (event) => events.push(event),
    requestAnimationFrame: (callback) => frames.push(callback),
  };

  const context = {
    window,
    document,
    localStorage,
    NodeFilter: { SHOW_TEXT: 4, FILTER_REJECT: 2, FILTER_ACCEPT: 1 },
    CustomEvent: class { constructor(type, options) { this.type = type; this.detail = options && options.detail; } },
    MutationObserver: FakeMutationObserver,
  };
  vm.runInContext(SCRIPT, vm.createContext(context), { filename: path.join(ROOT, "app/static/i18n.js") });

  return {
    i18n: window.FridgeChefI18n,
    window,
    document,
    events,
    frames,
    appended,
    created,
    observers,
    readyListeners,
    async flush() { await new Promise((resolve) => setImmediate(resolve)); },
    fireReady() {
      for (const { callback } of readyListeners.splice(0)) callback({ type: "DOMContentLoaded" });
    },
    runFrames() {
      while (frames.length) frames.shift()();
    },
  };
}

test("translates DOM text and attributes, caches sources, ignores scripts and restores Chinese", async () => {
  const heading = text("登录", "H1");
  const tagline = text("健康饮食管家", "P");
  const scriptText = text("登录", "SCRIPT");
  const styleText = text("设置", "STYLE");
  const orphanText = text("登录", "P", null);
  const allAttrs = new FakeElement("INPUT", { placeholder: "用户名", "aria-label": "密码", title: "发送" });
  const titleOnly = new FakeElement("BUTTON", { title: "设置" });
  const missingAttrs = new FakeElement("DIV");
  const h = harness({
    savedLang: "en",
    textNodes: [heading, tagline, scriptText, styleText, orphanText],
    attrElements: [allAttrs, titleOnly, missingAttrs],
  });

  assert.equal(h.document.documentElement.lang, "en");
  assert.equal(h.document.documentElement.dir, "ltr");
  assert.equal(heading.nodeValue, "Log in");
  assert.equal(tagline.nodeValue, "Diet & Health Assistant");
  assert.equal(scriptText.nodeValue, "登录");
  assert.equal(styleText.nodeValue, "设置");
  assert.equal(orphanText.nodeValue, "登录");
  assert.equal(allAttrs.getAttribute("placeholder"), "Username");
  assert.equal(allAttrs.getAttribute("aria-label"), "Password");
  assert.equal(allAttrs.getAttribute("title"), "Send");
  assert.equal(titleOnly.getAttribute("title"), "Settings");
  assert.equal(missingAttrs.getAttribute("placeholder"), null);

  // 同一节点再次 apply 不重复翻译（rendered 与当前值相同，继续用缓存的源文案）。
  h.i18n.apply();
  assert.equal(heading.nodeValue, "Log in");
  assert.equal(allAttrs.getAttribute("placeholder"), "Username");

  await h.i18n.setLanguage("es");
  assert.equal(heading.nodeValue, "Iniciar sesión");
  assert.equal(tagline.nodeValue, "Asistente de Dieta y Salud");
  assert.equal(allAttrs.getAttribute("placeholder"), "Nombre de usuario");
  assert.equal(titleOnly.getAttribute("title"), "Ajustes");

  await h.i18n.setLanguage("zh-CN");
  assert.equal(heading.nodeValue, "登录");
  assert.equal(tagline.nodeValue, "健康饮食管家");
  assert.equal(allAttrs.getAttribute("placeholder"), "用户名");
  assert.equal(allAttrs.getAttribute("title"), "发送");

  // 页面异步改了文案/属性后，下次 apply 要识别新源文案，而不是继续用旧缓存。
  heading.nodeValue = "设置";
  allAttrs.setAttribute("placeholder", "设置");
  await h.i18n.setLanguage("en");
  assert.equal(heading.nodeValue, "Settings");
  assert.equal(allAttrs.getAttribute("placeholder"), "Settings");
  assert.equal(scriptText.nodeValue, "登录");
});

test("handles whitespace, empty strings, missing dictionaries and invalid saved languages", () => {
  const en = harness({ savedLang: "en" }).i18n;
  assert.equal(en.t("  登录  "), "  Log in  ");
  assert.equal(en.t("   "), "   ");
  assert.equal(en.t("登录", { unknown: "ignored" }), "Log in");
  assert.equal(en.t("{days} 天", { days: 0 }), "0 days");
  assert.equal(en.t("没有这条翻译的句子", { days: 3 }), "没有这条翻译的句子");

  const zh = harness({ savedLang: "zh-CN" }).i18n;
  assert.equal(zh.t("{days} 天", { days: 3 }), "3 天");
  assert.equal(zh.t("{days} 天"), "{days} 天");
  assert.equal(harness({ savedLang: "not-a-language" }).i18n.getLanguage(), "zh-CN");
});

test("setLanguage lazily loads one locale chunk, shares an in-flight load and keeps Chinese when a locale key is missing", async () => {
  const heading = text("登录", "H1");
  const h = harness({ savedLang: "zh-CN", textNodes: [heading] });
  assert.equal(heading.nodeValue, "登录");

  const first = h.i18n.setLanguage("ja");
  assert.equal(heading.nodeValue, "登录");
  assert.equal(h.i18n.t("登录"), "登录");
  assert.equal(h.appended.length, 1);
  const script = h.appended[0];
  assert.equal(script.src, "/static/locales/ja.js");
  assert.equal(script.async, true);

  const second = h.i18n.setLanguage("ja");
  assert.equal(h.appended.length, 1);
  assert.equal(h.created.length, 1);

  h.window.FridgeChefLocales = { ja: { "登录": "ログイン" } };
  script.onload();
  await Promise.all([first, second]);
  assert.equal(h.i18n.dictionaries.ja["登录"], "ログイン");
  assert.equal(heading.nodeValue, "ログイン");
  assert.equal(h.document.documentElement.lang, "ja");
  assert.equal(h.events.at(-1).type, "fridgechef:languagechanged");
  assert.equal(h.events.at(-1).detail.language, "ja");
  assert.equal(h.i18n.t("设置"), "设置");

  await h.i18n.setLanguage("zh-CN");
  assert.equal(heading.nodeValue, "登录");
});

test("a stale locale load does not overwrite the built-in language picked while it was loading", async () => {
  const heading = text("登录", "H1");
  const h = harness({ savedLang: "zh-CN", textNodes: [heading] });
  const pending = h.i18n.setLanguage("ja");
  const script = h.appended[0];
  await h.i18n.setLanguage("en");
  assert.equal(heading.nodeValue, "Log in");
  const eventsBefore = h.events.length;

  h.window.FridgeChefLocales = { ja: { "登录": "ログイン" } };
  script.onload();
  await pending;
  assert.equal(h.i18n.getLanguage(), "en");
  assert.equal(heading.nodeValue, "Log in");
  assert.equal(h.events.length, eventsBefore);
  assert.equal(h.i18n.dictionaries.ja["登录"], "ログイン");
});

test("missing or malformed locale data clears the in-flight entry and can be retried", async () => {
  const heading = text("登录", "H1");
  const h = harness({ savedLang: "zh-CN", textNodes: [heading] });
  const before = h.events.length;

  const missing = h.i18n.setLanguage("ko");
  h.window.FridgeChefLocales = {};
  h.appended[0].onload();
  await missing;
  assert.equal(h.appended.length, 1);
  assert.equal(h.document.documentElement.lang, "zh-CN");
  assert.equal(heading.nodeValue, "登录");
  assert.equal(h.events.length, before);

  const malformed = h.i18n.setLanguage("ko");
  h.window.FridgeChefLocales = { ko: "not-an-object" };
  h.appended[1].onload();
  await malformed;
  assert.equal(h.appended.length, 2);
  assert.equal(heading.nodeValue, "登录");

  const retry = h.i18n.setLanguage("ko");
  assert.equal(h.appended.length, 3);
  h.window.FridgeChefLocales = { ko: { "登录": "로그인" } };
  h.appended[2].onload();
  await retry;
  assert.equal(heading.nodeValue, "로그인");
  assert.equal(h.document.documentElement.lang, "ko");
  assert.equal(h.events.at(-1).detail.language, "ko");
});

test("script onerror is swallowed by setLanguage, clears the entry and allows retry; head fallback works", async () => {
  const heading = text("登录", "H1");
  const h = harness({ savedLang: "zh-CN", textNodes: [heading], withHead: false });
  const failed = h.i18n.setLanguage("fr");
  assert.equal(h.appended.length, 1);
  assert.equal(h.appended[0].src, "/static/locales/fr.js");
  h.appended[0].onerror();
  await failed;
  assert.equal(h.document.documentElement.lang, "zh-CN");
  assert.equal(heading.nodeValue, "登录");

  const retry = h.i18n.setLanguage("fr");
  assert.equal(h.appended.length, 2);
  h.window.FridgeChefLocales = { fr: { "登录": "FR-LOGIN" } };
  h.appended[1].onload();
  await retry;
  assert.equal(heading.nodeValue, "FR-LOGIN");
  assert.equal(h.document.documentElement.lang, "fr");
});

test("DOMContentLoaded starts translation and the observer coalesces mutations into one frame", () => {
  const heading = text("登录", "H1");
  const h = harness({ savedLang: "en", readyState: "loading", textNodes: [heading] });
  assert.equal(h.document.documentElement.lang, "");
  assert.equal(h.observers.length, 0);
  assert.equal(h.readyListeners.length, 1);
  assert.equal(h.readyListeners[0].options.once, true);

  h.fireReady();
  assert.equal(h.document.documentElement.lang, "en");
  assert.equal(heading.nodeValue, "Log in");
  assert.equal(h.observers.length, 1);
  const observer = h.observers[0];
  assert.equal(observer.target, h.document.documentElement);
  assert.deepEqual({ ...observer.options, attributeFilter: Array.from(observer.options.attributeFilter) }, {
    subtree: true,
    childList: true,
    characterData: true,
    attributes: true,
    attributeFilter: ["placeholder", "aria-label", "title"],
  });
  assert.equal(h.frames.length, 0);

  heading.nodeValue = "设置";
  observer.trigger();
  observer.trigger();
  assert.equal(h.frames.length, 1);
  h.runFrames();
  assert.equal(heading.nodeValue, "Settings");

  heading.nodeValue = "发送";
  observer.trigger();
  assert.equal(h.frames.length, 1);
  h.runFrames();
  assert.equal(heading.nodeValue, "Send");
});

test("complete documents start immediately; RTL dictionaries apply direction and attributes", () => {
  const heading = text("登录", "H1");
  const attr = new FakeElement("INPUT", { placeholder: "登录", "aria-label": "设置" });
  const h = harness({
    savedLang: "ar",
    readyState: "complete",
    textNodes: [heading],
    attrElements: [attr],
    locales: { ar: { "登录": "AR-LOGIN", "设置": "AR-SETTINGS" } },
  });
  assert.equal(h.document.documentElement.lang, "ar");
  assert.equal(h.document.documentElement.dir, "rtl");
  assert.equal(heading.nodeValue, "AR-LOGIN");
  assert.equal(attr.getAttribute("placeholder"), "AR-LOGIN");
  assert.equal(attr.getAttribute("aria-label"), "AR-SETTINGS");
  assert.equal(attr.getAttribute("title"), null);
  assert.equal(h.observers.length, 1);
});

test("start retries a missing saved locale, applies after load and installs the observer", async () => {
  const heading = text("登录", "H1");
  const h = harness({ savedLang: "de", readyState: "complete", textNodes: [heading] });
  assert.equal(h.appended.length, 1);
  assert.equal(h.appended[0].src, "/static/locales/de.js");
  assert.equal(h.document.documentElement.lang, "");
  assert.equal(h.observers.length, 0);

  h.window.FridgeChefLocales = { de: { "登录": "DE-LOGIN" } };
  h.appended[0].onload();
  await h.flush();
  assert.equal(heading.nodeValue, "DE-LOGIN");
  assert.equal(h.document.documentElement.lang, "de");
  assert.equal(h.observers.length, 1);
});

test("start skips applying a late locale if the saved language changed during loading", async () => {
  const heading = text("登录", "H1");
  const h = harness({ savedLang: "de", readyState: "complete", textNodes: [heading] });
  await h.i18n.setLanguage("en");
  assert.equal(heading.nodeValue, "Log in");
  assert.equal(h.observers.length, 0);

  h.window.FridgeChefLocales = { de: { "登录": "DE-LOGIN" } };
  h.appended[0].onload();
  await h.flush();
  assert.equal(h.i18n.getLanguage(), "en");
  assert.equal(heading.nodeValue, "Log in");
  assert.equal(h.document.documentElement.lang, "en");
  assert.equal(h.observers.length, 1);
});

test("start installs the observer even when the saved locale chunk fails to load", async () => {
  const heading = text("登录", "H1");
  const h = harness({ savedLang: "fr", readyState: "complete", textNodes: [heading] });
  assert.equal(h.appended.length, 1);
  h.appended[0].onerror();
  await h.flush();
  assert.equal(h.document.documentElement.lang, "");
  assert.equal(heading.nodeValue, "登录");
  assert.equal(h.observers.length, 1);
});
