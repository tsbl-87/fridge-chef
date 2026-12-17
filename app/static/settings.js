(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const LANGUAGE_KEY = "fridgechef_language";
  const SPEAK_KEY = "fridgechef_auto_speak";
  const VOLUME_KEY = "fridgechef_tts_volume";
  const TOKEN_KEY = "fridgechef_token";
  const languages = ["zh-CN", "en", "es"];

  const ttsEnabled = $("ttsEnabled");
  const ttsVolume = $("ttsVolume");
  const ttsVolumeValue = $("ttsVolumeValue");
  const status = $("settingsStatus");
  const currentMode = $("currentMode");
  const modeDetail = $("modeDetail");
  const languageInputs = document.querySelectorAll('input[name="language"]');

  function currentLanguage() {
    const saved = localStorage.getItem(LANGUAGE_KEY) || "zh-CN";
    return languages.includes(saved) ? saved : "zh-CN";
  }

  function showStatus(message) {
    status.textContent = message;
  }

  function labelFromDictionary(key) {
    const i18n = window.FridgeChefI18n;
    return i18n ? i18n.t(key) : key;
  }

  function syncLanguageControls() {
    const lang = currentLanguage();
    languageInputs.forEach((input) => {
      input.checked = input.value === lang;
    });
  }

  function syncVoiceControls() {
    ttsEnabled.checked = localStorage.getItem(SPEAK_KEY) !== "0";
    const raw = localStorage.getItem(VOLUME_KEY);
    const stored = raw === null ? NaN : Number(raw);
    const percent = Number.isFinite(stored) && stored >= 0 && stored <= 100 ? stored : 100;
    ttsVolume.value = String(percent);
    ttsVolumeValue.textContent = percent + "%";
    ttsVolume.disabled = !ttsEnabled.checked;
  }

  function applyAndStoreLanguage(value) {
    localStorage.setItem(LANGUAGE_KEY, value);
    if (window.FridgeChefI18n) {
      window.FridgeChefI18n.setLanguage(value);
    }
    syncLanguageControls();
    showStatus(labelFromDictionary("设置已保存。"));
    loadCurrentMode();
  }

  function applyAndStoreVoice() {
    localStorage.setItem(SPEAK_KEY, ttsEnabled.checked ? "1" : "0");
    localStorage.setItem(VOLUME_KEY, String(ttsVolume.value));
    ttsVolumeValue.textContent = ttsVolume.value + "%";
    ttsVolume.disabled = !ttsEnabled.checked;
    showStatus(labelFromDictionary("设置已保存。"));
  }

  function onLanguageChange(event) {
    if (event.target.checked) applyAndStoreLanguage(event.target.value);
  }

  function onVoiceChange() {
    applyAndStoreVoice();
  }

  function setModeText(mode, detail) {
    currentMode.textContent = mode;
    modeDetail.textContent = detail;
  }

  function modeFromProfile(data) {
    if (!data || !data.profile) {
      return { label: labelFromDictionary("普通（默认）"), detail: labelFromDictionary("默认是普通模式。要切换健身或医疗健康，去聊天里说「选择健身目标」或「医疗健康」。") };
    }
    const direction = data.profile.direction;
    const labels = { fitness: "健身", healthy: "普通", medical: "医疗健康" };
    const label = labels[direction] || "普通";
    if (direction === "fitness" && Array.isArray(data.profile.fitness_goals) && data.profile.fitness_goals.length) {
      return {
        label: labelFromDictionary("健身"),
        detail: labelFromDictionary("当前已选健身目标；要改目标，去聊天里说「选择健身目标」。"),
      };
    }
    if (direction === "medical") {
      return {
        label: labelFromDictionary("医疗健康"),
        detail: labelFromDictionary("只做健康信息参考，不诊断、不开药、不能替代医生。要改模式，去聊天里说「医疗健康」或「选择健身目标」。"),
      };
    }
    return {
      label: labelFromDictionary("普通（默认）"),
      detail: labelFromDictionary("默认是普通模式。要切换健身或医疗健康，去聊天里说「选择健身目标」或「医疗健康」。"),
    };
  }

  async function loadCurrentMode() {
    const token = localStorage.getItem(TOKEN_KEY) || "";
    if (!token) {
      const view = modeFromProfile(null);
      setModeText(view.label, view.detail);
      return;
    }
    try {
      const response = await fetch("/api/profile", {
        headers: { Authorization: "Bearer " + token },
      });
      if (!response.ok) throw new Error("profile unavailable");
      const data = await response.json();
      const view = modeFromProfile(data);
      setModeText(view.label, view.detail);
    } catch (_error) {
      const view = modeFromProfile(null);
      setModeText(view.label, view.detail);
    }
  }

  languageInputs.forEach((input) => input.addEventListener("change", onLanguageChange));
  ttsEnabled.addEventListener("change", onVoiceChange);
  ttsVolume.addEventListener("input", () => {
    ttsVolumeValue.textContent = ttsVolume.value + "%";
  });
  ttsVolume.addEventListener("change", onVoiceChange);

  syncLanguageControls();
  syncVoiceControls();
  loadCurrentMode();
})();
