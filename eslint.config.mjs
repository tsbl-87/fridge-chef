// ESLint 9 flat config：只检查 we b 前端原生脚本（不检查第三方 swagger-ui 与生成的多语言数据文件）。
const browserGlobals = Object.fromEntries(
  [
    "window", "document", "navigator", "location", "history", "localStorage", "sessionStorage",
    "console", "fetch", "URL", "URLSearchParams", "AbortController", "FormData", "Blob", "File",
    "FileReader", "Image", "Event", "CustomEvent", "MutationObserver", "IntersectionObserver",
    "HTMLElement", "Node", "NodeFilter", "SpeechSynthesisUtterance", "speechSynthesis",
    "MediaRecorder", "AudioContext", "crypto", "alert", "confirm", "prompt", "atob", "btoa",
    "performance", "DOMException", "TextEncoder", "TextDecoder", "structuredClone",
    "queueMicrotask", "matchMedia", "getComputedStyle", "screen", "WebSocket", "Notification",
    "ClipboardItem", "requestAnimationFrame", "cancelAnimationFrame", "setTimeout", "clearTimeout",
    "setInterval", "clearInterval", "ResizeObserver", "Audio", "EventSource", "Worker",
    "Headers", "Request", "Response", "Element", "HTMLInputElement", "HTMLButtonElement", "HTMLCanvasElement",
  ].map((name) => [name, "readonly"]),
);

export default [
  {
    ignores: [
      "app/static/swagger-ui/**",
      "app/static/locales.js",
      "app/static/locales/**",
      "node_modules/**",
      "e2e-artifacts/**",
    ],
  },
  {
    files: ["app/static/**/*.js"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "script",
      globals: browserGlobals,
    },
    rules: {
      "no-undef": "error",
      "no-unreachable": "error",
      "no-dupe-keys": "error",
      "no-dupe-args": "error",
      "no-redeclare": "error",
      "no-const-assign": "error",
      "no-unused-vars": ["error", { "args": "none", "caughtErrors": "none", "varsIgnorePattern": "^_" }],
      "no-empty": ["error", { "allowEmptyCatch": true }],
      "no-fallthrough": "error",
      "use-isnan": "error",
      "valid-typeof": "error",
      "no-self-assign": "error",
      "no-cond-assign": "off",
      "no-control-regex": "off",
      "no-constant-condition": "off",
    },
  },
];
