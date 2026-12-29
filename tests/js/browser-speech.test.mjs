// 浏览器语音识别兜底（无服务器离线语音引擎时）的 Node 行为测试。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const SCRIPT = fs.readFileSync(path.join(ROOT, "app/static/browser-speech.js"), "utf8");

function result(text, isFinal) {
  const row = [{ transcript: text }];
  row.isFinal = isFinal;
  return row;
}

function harness(withRecognition = true) {
  const instances = [];
  class FakeRecognition {
    constructor() {
      instances.push(this);
      this.started = false;
      this.stopped = false;
      this.aborted = false;
    }
    start() { this.started = true; }
    stop() { this.stopped = true; this.onend && this.onend(); }
    abort() { this.aborted = true; this.onend && this.onend(); }
  }
  const context = { window: {} };
  if (withRecognition) context.window.SpeechRecognition = FakeRecognition;
  vm.runInContext(SCRIPT, vm.createContext(context), {
    filename: path.join(ROOT, "app/static/browser-speech.js"),
  });
  return { api: context.window.FridgeChefBrowserSpeech, instances };
}

test("reports unsupported browsers without throwing on load", () => {
  const { api } = harness(false);
  assert.equal(api.isSupported(), false);
  assert.throws(() => api.start(), /unavailable/);
});

test("collects final and interim results and resolves after stop", () => {
  const { api, instances } = harness();
  assert.equal(api.isSupported(), true);
  const seen = { interim: [], results: [] };
  const session = api.start({
    onInterim: (finalText, interim) => seen.interim.push([finalText, interim]),
    onResult: (text) => seen.results.push(text),
    onError: () => assert.fail("unexpected error"),
  });
  const recognition = instances[0];
  assert.equal(recognition.started, true);
  assert.equal(recognition.lang, "zh-CN");
  assert.equal(recognition.continuous, true);
  assert.equal(recognition.interimResults, true);
  recognition.onresult({ results: [result("今天", true), result("吃", false)] });
  recognition.onresult({
    results: [result("今天", true), result("吃什么", false)],
  });
  session.stop();
  assert.equal(recognition.stopped, true);
  assert.deepEqual(seen.interim, [
    ["今天", "吃"],
    ["今天", "吃什么"],
  ]);
  assert.deepEqual(seen.results, ["今天吃什么"]);
});

test("maps browser errors and does not emit a result after error", () => {
  const { api, instances } = harness();
  const errors = [];
  let results = 0;
  let ended = 0;
  api.start({
    onError: (error) => errors.push(error),
    onEnd: () => { ended += 1; },
    onResult: () => { results += 1; },
  });
  const recognition = instances[0];
  recognition.onerror({ error: "not-allowed" });
  recognition.onend();
  assert.equal(errors.length, 1);
  assert.equal(errors[0].code, "not-allowed");
  assert.match(errors[0].message, /权限/);
  assert.equal(results, 0);
  assert.equal(ended, 1);
});

test("abort suppresses callbacks", () => {
  const { api, instances } = harness();
  let called = 0;
  const session = api.start({
    onInterim: () => { called += 1; },
    onResult: () => { called += 1; },
    onError: () => { called += 1; },
    onEnd: () => { called += 1; },
  });
  const recognition = instances[0];
  session.abort();
  recognition.onresult({ results: [result("不应出现", false)] });
  recognition.onerror({ error: "aborted" });
  recognition.onend();
  assert.equal(recognition.aborted, true);
  assert.equal(called, 0);
});
