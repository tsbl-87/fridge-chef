(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const LANGUAGE_KEY = "fridgechef_language";
  const SPEAK_KEY = "fridgechef_auto_speak";
  const VOLUME_KEY = "fridgechef_tts_volume";
  const TOKEN_KEY = "fridgechef_token";
  const LANGUAGE_OPTIONS = [
    { code: "zh-CN", name: "简体中文", search: "chinese simplified 简体 繁体 英文 中文 简体中文" },
    { code: "zh-TW", name: "繁體中文", search: "chinese traditional 繁體 繁体 中文" },
    { code: "en", name: "English", search: "english 英语 英文" },
    { code: "es", name: "Español", search: "spanish espanol 西班牙语" },
    { code: "ja", name: "日本語", search: "japanese 日语" },
    { code: "ko", name: "한국어", search: "korean 韩语" },
    { code: "fr", name: "Français", search: "french francais 法语" },
    { code: "de", name: "Deutsch", search: "german 德语" },
    { code: "it", name: "Italiano", search: "italian 意大利语" },
    { code: "pt", name: "Português", search: "portuguese portugues 葡萄牙语" },
    { code: "ru", name: "Русский", search: "russian 俄语" },
    { code: "ar", name: "العربية", search: "arabic 阿拉伯语" },
    { code: "hi", name: "हिन्दी", search: "hindi 印地语" },
    { code: "th", name: "ไทย", search: "thai 泰语" },
    { code: "vi", name: "Tiếng Việt", search: "vietnamese tieng viet 越南语" },
    { code: "id", name: "Bahasa Indonesia", search: "indonesian 印尼语" },
    { code: "tr", name: "Türkçe", search: "turkish turkce 土耳其语" },
    { code: "nl", name: "Nederlands", search: "dutch 荷兰语" },
    { code: "pl", name: "Polski", search: "polish 波兰语" },
    { code: "sv", name: "Svenska", search: "swedish 瑞典语" },
    { code: "uk", name: "Українська", search: "ukrainian 乌克兰语" },
    { code: "cs", name: "Čeština", search: "czech cestina 捷克语" },
    { code: "da", name: "Dansk", search: "danish 丹麦语" },
  ];
  const languages = LANGUAGE_OPTIONS.map((option) => option.code);

  const autoSpeakToggle = $("autoSpeakToggle");
  const ttsVolume = $("ttsVolume");
  const ttsVolumeValue = $("ttsVolumeValue");
  const status = $("settingsStatus");
  const currentMode = $("currentMode");
  const modeDetail = $("modeDetail");
  const languagePicker = $("languagePicker");
  const languageButton = $("languageButton");
  const languageCurrent = $("languageCurrent");
  const languageMenu = $("languageMenu");
  const languageSearch = $("languageSearch");
  const languageList = $("languageList");
  const languageNoResults = $("languageNoResults");
  const exportDataBtn = $("exportDataBtn");
  const deleteAccountBtn = $("deleteAccountBtn");
  const privacyStatus = $("privacyStatus");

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

  function normalizeSearch(value) {
    return (value || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
  }

  function languageOption(code) {
    return LANGUAGE_OPTIONS.find((option) => option.code === code) || LANGUAGE_OPTIONS[0];
  }

  function renderLanguageOptions(query = "") {
    const needle = normalizeSearch(query.trim());
    const selected = currentLanguage();
    let visible = 0;
    languageList.textContent = "";
    for (const option of LANGUAGE_OPTIONS) {
      if (needle && !normalizeSearch(option.name + " " + option.search).includes(needle)) continue;
      const item = document.createElement("li");
      item.className = "lang-option";
      item.setAttribute("role", "option");
      item.setAttribute("tabindex", "-1");
      item.dataset.language = option.code;
      item.setAttribute("aria-selected", String(option.code === selected));
      const name = document.createElement("span");
      name.textContent = option.name;
      const check = document.createElement("span");
      check.className = "lang-check";
      check.setAttribute("aria-hidden", "true");
      check.textContent = "✓";
      item.append(name, check);
      item.addEventListener("click", () => chooseLanguage(option.code));
      languageList.appendChild(item);
      visible += 1;
    }
    languageNoResults.hidden = visible > 0;
  }

  function syncLanguageControls() {
    const option = languageOption(currentLanguage());
    languageCurrent.textContent = option.name;
    renderLanguageOptions(languageSearch.value);
  }

  function openLanguageMenu() {
    if (!languageMenu.hidden) return;
    languageMenu.hidden = false;
    languageButton.setAttribute("aria-expanded", "true");
    languageSearch.value = "";
    renderLanguageOptions("");
    languageSearch.focus();
  }

  function closeLanguageMenu(returnFocus = false) {
    if (languageMenu.hidden) return;
    languageMenu.hidden = true;
    languageButton.setAttribute("aria-expanded", "false");
    if (returnFocus) languageButton.focus();
  }

  function chooseLanguage(code) {
    closeLanguageMenu(true);
    applyAndStoreLanguage(code);
  }

  function syncVoiceControls() {
    autoSpeakToggle.checked = localStorage.getItem(SPEAK_KEY) !== "0";
    const raw = localStorage.getItem(VOLUME_KEY);
    const stored = raw === null ? NaN : Number(raw);
    const percent = Number.isFinite(stored) && stored >= 0 && stored <= 100 ? stored : 100;
    ttsVolume.value = String(percent);
    ttsVolumeValue.textContent = percent + "%";
    ttsVolume.disabled = !autoSpeakToggle.checked;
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
    localStorage.setItem(SPEAK_KEY, autoSpeakToggle.checked ? "1" : "0");
    localStorage.setItem(VOLUME_KEY, String(ttsVolume.value));
    ttsVolumeValue.textContent = ttsVolume.value + "%";
    ttsVolume.disabled = !autoSpeakToggle.checked;
    showStatus(labelFromDictionary("设置已保存。"));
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

  function setPrivacyStatus(message, isError) {
    privacyStatus.textContent = message;
    privacyStatus.style.color = isError ? "#8f2c22" : "";
  }

  function errorDetail(data, fallback) {
    if (data && typeof data.detail === "string") return data.detail;
    return fallback;
  }

  async function exportMyData() {
    const token = localStorage.getItem(TOKEN_KEY) || "";
    if (!token) {
      setPrivacyStatus("请先登录后再导出。", true);
      return;
    }
    exportDataBtn.disabled = true;
    setPrivacyStatus("正在准备导出文件…", false);
    try {
      const response = await fetch("/api/me/export", {
        headers: { Authorization: "Bearer " + token },
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(errorDetail(data, "导出失败，请稍后再试。"));
      }
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "fridgechef-data-" + new Date().toISOString().slice(0, 10) + ".json";
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      setPrivacyStatus("数据已导出；文件仅保存在你的设备上。", false);
    } catch (error) {
      setPrivacyStatus(error.message || "导出失败，请稍后再试。", true);
    } finally {
      exportDataBtn.disabled = false;
    }
  }

  async function deleteMyAccount() {
    const token = localStorage.getItem(TOKEN_KEY) || "";
    if (!token) {
      setPrivacyStatus("请先登录后再删除账号。", true);
      return;
    }
    const password = window.prompt("删除账号会永久清除你的档案、记录和聊天，无法恢复。请输入当前密码确认：");
    if (password === null) return;
    if (!password) {
      setPrivacyStatus("未输入密码，账号未删除。", true);
      return;
    }
    if (!window.confirm("最后一次确认：确定永久删除账号吗？")) return;
    deleteAccountBtn.disabled = true;
    setPrivacyStatus("正在删除账号…", false);
    try {
      const response = await fetch("/api/me", {
        method: "DELETE",
        headers: {
          Authorization: "Bearer " + token,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ password }),
      });
      const data = await response.json().catch(() => null);
      if (response.status !== 204) {
        throw new Error(errorDetail(data, "删除失败，请稍后再试。"));
      }
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem("fridgechef_refresh_token");
      setPrivacyStatus("账号已删除。即将返回登录页。", false);
      window.setTimeout(() => window.location.assign("/ui"), 800);
    } catch (error) {
      deleteAccountBtn.disabled = false;
      setPrivacyStatus(error.message || "删除失败，请稍后再试。", true);
    }
  }

  languageButton.addEventListener("click", () => {
    if (languageMenu.hidden) openLanguageMenu();
    else closeLanguageMenu(true);
  });
  languageButton.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      openLanguageMenu();
    }
  });
  languageSearch.addEventListener("input", () => {
    renderLanguageOptions(languageSearch.value);
  });
  languageSearch.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      closeLanguageMenu(true);
    } else if (event.key === "Enter") {
      event.preventDefault();
      const first = languageList.querySelector(".lang-option:not([hidden])");
      if (first) first.click();
    }
  });
  languageList.addEventListener("keydown", (event) => {
    const options = Array.from(languageList.querySelectorAll(".lang-option:not([hidden])"));
    if (event.key === "Escape") {
      event.preventDefault();
      closeLanguageMenu(true);
      return;
    }
    if ((event.key === "Enter" || event.key === " ") && document.activeElement
        && document.activeElement.classList.contains("lang-option")) {
      event.preventDefault();
      document.activeElement.click();
      return;
    }
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const index = options.indexOf(document.activeElement);
    const nextIndex = event.key === "ArrowDown"
      ? Math.min(index + 1, options.length - 1)
      : Math.max(index - 1, 0);
    if (index === -1 && options[0]) {
      options[event.key === "ArrowDown" ? 0 : options.length - 1].focus();
    } else if (options[nextIndex]) {
      options[nextIndex].focus();
    }
  });
  document.addEventListener("click", (event) => {
    if (!languagePicker.contains(event.target)) closeLanguageMenu(false);
  });
  autoSpeakToggle.addEventListener("change", onVoiceChange);
  ttsVolume.addEventListener("input", () => {
    ttsVolumeValue.textContent = ttsVolume.value + "%";
  });
  ttsVolume.addEventListener("change", onVoiceChange);
  exportDataBtn.addEventListener("click", exportMyData);
  deleteAccountBtn.addEventListener("click", deleteMyAccount);

  window.addEventListener("storage", (event) => {
    if (event.key === SPEAK_KEY || event.key === VOLUME_KEY) syncVoiceControls();
  });
  window.addEventListener("pageshow", syncVoiceControls);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) syncVoiceControls();
  });

  syncLanguageControls();
  syncVoiceControls();
  loadCurrentMode();
})();
