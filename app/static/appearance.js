/* 全站外观偏好：设置页写入，其他页面在首次绘制前按同一份本地偏好应用。 */
(() => {
  "use strict";
  const FONT_KEY = "fridgechef_font_scale";
  const MOTION_KEY = "fridgechef_reduce_motion";
  const root = document.documentElement;

  function read(key, fallback) {
    try {
      const value = localStorage.getItem(key);
      return value === null ? fallback : value;
    } catch (_error) {
      return fallback;
    }
  }

  function readState() {
    return {
      fontScale: read(FONT_KEY, "standard") === "large" ? "large" : "standard",
      reduceMotion: read(MOTION_KEY, "0") === "1",
    };
  }

  function apply() {
    const state = readState();
    root.dataset.fontScale = state.fontScale;
    root.dataset.reduceMotion = state.reduceMotion ? "1" : "0";
    return state;
  }

  function write(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch (_error) {
      /* 本地存储不可用时仍把当前页面切到所选外观。 */
    }
    return apply();
  }

  apply();
  window.addEventListener("storage", (event) => {
    if (event.key === FONT_KEY || event.key === MOTION_KEY) apply();
  });
  window.FridgeChefAppearance = {
    FONT_KEY,
    MOTION_KEY,
    readState,
    apply,
    setFontScale(value) {
      return write(FONT_KEY, value === "large" ? "large" : "standard");
    },
    setReduceMotion(value) {
      return write(MOTION_KEY, value ? "1" : "0");
    },
  };
})();
