// 麦克风选择（audio-input.js）：优先真实设备，失败时回退默认输入。
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const SCRIPT = fs.readFileSync(path.join(ROOT, "app/static/audio-input.js"), "utf8");
const plain = (value) => JSON.parse(JSON.stringify(value));

function harness(mediaDevices) {
  const window = {};
  const context = {
    window,
    navigator: { mediaDevices },
    console,
  };
  vm.runInContext(SCRIPT, vm.createContext(context), {
    filename: path.join(ROOT, "app/static/audio-input.js"),
  });
  return window.FridgeChefAudioInput;
}

test("filters remote or virtual audio input devices", () => {
  const api = harness({});
  const devices = [
    { kind: "audioinput", deviceId: "remote", label: "ToDesk Virtual Audio" },
    { kind: "audioinput", deviceId: "mic", label: "Realtek Microphone" },
    { kind: "videoinput", deviceId: "cam", label: "USB Camera" },
  ];
  assert.equal(api.pickAudioInputId(devices), "mic");
  assert.equal(api.pickAudioInputId([]), "");
});

test("opens the chosen physical microphone with exact deviceId", async () => {
  const calls = [];
  const api = harness({
    enumerateDevices: async () => [
      { kind: "audioinput", deviceId: "remote", label: "Remote Audio" },
      { kind: "audioinput", deviceId: "mic", label: "Microphone Array" },
    ],
    getUserMedia: async (constraints) => {
      calls.push(constraints);
      return { stream: true };
    },
  });
  const result = await api.openMicrophone();
  assert.deepEqual(plain(result), { stream: true });
  assert.deepEqual(plain(calls), [{ audio: { deviceId: { exact: "mic" } } }]);
});

test("falls back to the default microphone when the chosen device is unavailable", async () => {
  const calls = [];
  const api = harness({
    enumerateDevices: async () => [
      { kind: "audioinput", deviceId: "mic", label: "Microphone Array" },
    ],
    getUserMedia: async (constraints) => {
      calls.push(constraints);
      if (calls.length === 1) throw new Error("device busy");
      return { stream: true };
    },
  });
  assert.deepEqual(plain(await api.openMicrophone()), { stream: true });
  assert.deepEqual(plain(calls), [
    { audio: { deviceId: { exact: "mic" } } },
    { audio: true },
  ]);
});

test("enumeration failure does not block the default microphone", async () => {
  const calls = [];
  const api = harness({
    enumerateDevices: async () => {
      throw new Error("permission required");
    },
    getUserMedia: async (constraints) => {
      calls.push(constraints);
      return { stream: true };
    },
  });
  assert.deepEqual(plain(await api.openMicrophone()), { stream: true });
  assert.deepEqual(plain(calls), [{ audio: true }]);
});
