(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const LANGUAGE_KEY = "fridgechef_language";
  const SPEAK_KEY = "fridgechef_auto_speak";
  const VOLUME_KEY = "fridgechef_tts_volume";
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
  const languagePicker = $("languagePicker");
  const languageButton = $("languageButton");
  const languageCurrent = $("languageCurrent");
  const languageMenu = $("languageMenu");
  const languageSearch = $("languageSearch");
  const languageList = $("languageList");
  const languageNoResults = $("languageNoResults");
  const exportDataBtn = $("exportDataBtn");
  const deleteAccountBtn = $("deleteAccountBtn");
  const deleteAccountConfirm = $("deleteAccountConfirm");
  const deleteAccountPassword = $("deleteAccountPassword");
  const confirmDeleteAccountBtn = $("confirmDeleteAccountBtn");
  const cancelDeleteAccountBtn = $("cancelDeleteAccountBtn");
  const privacyStatus = $("privacyStatus");
  const memoryList = $("memoryList");
  const memoryEnabledToggle = $("memoryEnabledToggle");
  const memoryStatus = $("memoryStatus");
  const memoryEmpty = $("memoryEmpty");
  const preferHighQualityProteinToggle = $("preferHighQualityProteinToggle");
  const proteinPrefStatus = $("proteinPrefStatus");
  const sensitiveConsentToggle = $("sensitiveConsentToggle");
  const saveSensitiveConsent = $("saveSensitiveConsent");
  const sensitiveConsentStatus = $("sensitiveConsentStatus");
  const settingsTabs = Array.from(document.querySelectorAll('.settings-category[role="tab"]'));
  const appearanceRadios = Array.from(document.querySelectorAll('input[name="settingsFontScale"]'));
  const reduceMotionToggle = $("reduceMotionToggle");
  const appearanceStatus = $("appearanceStatus");
  const settingsUsername = $("settingsUsername");
  const settingsAvatar = $("settingsAvatar");
  const settingsProfileSummary = $("settingsProfileSummary");
  const profileNameForm = $("profileNameForm");
  const settingsUsernameInput = $("settingsUsernameInput");
  const saveUsernameBtn = $("saveUsernameBtn");
  const profileAccountStatus = $("profileAccountStatus");
  const SETTINGS_CATEGORIES = ["general", "profile", "appearance", "privacy"];
  let loadedUsername = "";

  function categoryFromHash() {
    const hash = window.location.hash.replace(/^#/, "");
    return SETTINGS_CATEGORIES.includes(hash) ? hash : "general";
  }

  function activateSettingsCategory(category, { focus = false, updateHash = true } = {}) {
    const active = SETTINGS_CATEGORIES.includes(category) ? category : "general";
    for (const tab of settingsTabs) {
      const isActive = tab.dataset.settingsCategory === active;
      tab.classList.toggle("is-active", isActive);
      tab.setAttribute("aria-selected", String(isActive));
      tab.tabIndex = isActive ? 0 : -1;
      const panel = $(tab.getAttribute("aria-controls"));
      if (panel) panel.hidden = !isActive;
      if (isActive && focus) tab.focus();
    }
    if (updateHash) {
      const suffix = active === "general" ? "" : "#" + active;
      window.history.replaceState(null, "", window.location.pathname + window.location.search + suffix);
    }
  }

  settingsTabs.forEach((tab, index) => {
    tab.addEventListener("click", () => activateSettingsCategory(tab.dataset.settingsCategory));
    tab.addEventListener("keydown", (event) => {
      let next = null;
      if (event.key === "ArrowDown" || event.key === "ArrowRight") next = (index + 1) % settingsTabs.length;
      if (event.key === "ArrowUp" || event.key === "ArrowLeft") next = (index - 1 + settingsTabs.length) % settingsTabs.length;
      if (event.key === "Home") next = 0;
      if (event.key === "End") next = settingsTabs.length - 1;
      if (next === null) return;
      event.preventDefault();
      activateSettingsCategory(settingsTabs[next].dataset.settingsCategory, { focus: true });
    });
  });
  window.addEventListener("hashchange", () => activateSettingsCategory(categoryFromHash(), { updateHash: false }));
  activateSettingsCategory(categoryFromHash(), { updateHash: false });

  function setAppearanceStatus(message) {
    if (appearanceStatus) appearanceStatus.textContent = message;
  }

  function syncAppearanceControls() {
    const state = window.FridgeChefAppearance
      ? window.FridgeChefAppearance.readState()
      : { fontScale: "standard", reduceMotion: false };
    appearanceRadios.forEach((radio) => { radio.checked = radio.value === state.fontScale; });
    if (reduceMotionToggle) reduceMotionToggle.checked = Boolean(state.reduceMotion);
  }

  function updateFontScale() {
    const selected = appearanceRadios.find((radio) => radio.checked);
    if (window.FridgeChefAppearance) {
      window.FridgeChefAppearance.setFontScale(selected ? selected.value : "standard");
    }
    setAppearanceStatus("界面字号已更新，这台设备上的其他页面也会同步生效。");
  }

  function updateReduceMotion() {
    if (!reduceMotionToggle) return;
    if (window.FridgeChefAppearance) {
      window.FridgeChefAppearance.setReduceMotion(Boolean(reduceMotionToggle.checked));
    }
    setAppearanceStatus(
      reduceMotionToggle.checked ? "已减少动效。" : "已恢复页面动画与过渡。",
    );
  }

  appearanceRadios.forEach((radio) => radio.addEventListener("change", updateFontScale));
  if (reduceMotionToggle) reduceMotionToggle.addEventListener("change", updateReduceMotion);

  function setProfileAccountStatus(message, isError) {
    if (!profileAccountStatus) return;
    profileAccountStatus.textContent = message;
    profileAccountStatus.style.color = isError ? "#8f2c22" : "";
  }

  function profileSummaryText(data) {
    const profile = data && data.profile;
    if (!profile) return "尚未填写，去健身档案完善后会显示摘要";
    const parts = [];
    const height = Number(profile.height_cm);
    const weight = Number(profile.weight_kg);
    const kcal = Number(data.targets && data.targets.calorie_target_kcal);
    if (Number.isFinite(height)) parts.push("身高 " + height + " cm");
    if (Number.isFinite(weight)) parts.push("体重 " + weight + " kg");
    if (Number.isFinite(kcal) && kcal > 0) parts.push("每日目标 " + Math.round(kcal) + " kcal");
    return parts.length ? parts.join(" · ") : "已填写";
  }

  async function loadProfileHome() {
    try {
      const response = await fetch("/api/auth/me", { cache: "no-store" });
      if (!response.ok) throw new Error("account unavailable");
      const data = await response.json();
      loadedUsername = data.username || "";
      if (settingsUsername) settingsUsername.textContent = loadedUsername || "未命名";
      if (settingsAvatar) settingsAvatar.textContent = (loadedUsername.trim().slice(0, 1) || "FC").toUpperCase();
      if (settingsUsernameInput) {
        settingsUsernameInput.value = loadedUsername;
        settingsUsernameInput.disabled = false;
      }
      if (saveUsernameBtn) saveUsernameBtn.disabled = !loadedUsername;
    } catch (_error) {
      if (settingsUsername) settingsUsername.textContent = "未登录";
      if (settingsUsernameInput) settingsUsernameInput.disabled = true;
      if (saveUsernameBtn) saveUsernameBtn.disabled = true;
      setProfileAccountStatus("登录后可以查看账号并修改用户名。", true);
    }
    try {
      const directionResponse = await fetch("/api/profile/direction", { cache: "no-store" });
      const directionData = directionResponse.ok ? await directionResponse.json() : {};
      if (directionData.direction && directionData.direction !== "fitness") {
        if (settingsProfileSummary) {
          settingsProfileSummary.textContent = "当前对话模式不能查看健身档案，切到「健身」对话后可查看。";
        }
        return;
      }
      const response = await fetch("/api/profile", { cache: "no-store" });
      if (!response.ok) throw new Error("profile unavailable");
      const data = await response.json();
      if (settingsProfileSummary) settingsProfileSummary.textContent = profileSummaryText(data);
    } catch (_error) {
      if (settingsProfileSummary) {
        settingsProfileSummary.textContent = "健身档案只在健身对话中显示。";
      }
    }
  }

  async function saveProfileName(event) {
    if (event) event.preventDefault();
    if (!settingsUsernameInput || !saveUsernameBtn) return;
    const next = settingsUsernameInput.value.trim();
    if (next.length < 1 || next.length > 20) {
      setProfileAccountStatus("用户名需要 1–20 个字。", true);
      settingsUsernameInput.focus();
      return;
    }
    if (next === loadedUsername) {
      setProfileAccountStatus("用户名没有变化。", false);
      return;
    }
    saveUsernameBtn.disabled = true;
    setProfileAccountStatus("正在保存用户名…", false);
    try {
      const response = await fetch("/api/auth/me", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: next }),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(errorDetail(data, response.status === 401 ? "登录已过期，请重新登录。" : "用户名没有保存成功。"));
      }
      loadedUsername = (data && data.username) || next;
      if (settingsUsername) settingsUsername.textContent = loadedUsername;
      settingsUsernameInput.value = loadedUsername;
      if (settingsAvatar) settingsAvatar.textContent = (loadedUsername.trim().slice(0, 1) || "FC").toUpperCase();
      setProfileAccountStatus("用户名已更新。下次登录请使用新用户名。", false);
    } catch (error) {
      setProfileAccountStatus(error.message || "用户名没有保存成功。", true);
    } finally {
      saveUsernameBtn.disabled = false;
    }
  }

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

  function setPrivacyStatus(message, isError) {
    privacyStatus.textContent = message;
    privacyStatus.style.color = isError ? "#8f2c22" : "";
  }

  function errorDetail(data, fallback) {
    if (data && typeof data.detail === "string") return data.detail;
    return fallback;
  }

  async function exportMyData() {
    exportDataBtn.disabled = true;
    setPrivacyStatus("正在准备导出文件…", false);
    try {
      const response = await fetch("/api/me/export");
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

  // 删号确认完全放在当前页面内：不弹浏览器 prompt/confirm，避免遮住设置页。
  function openDeleteConfirm() {
    setPrivacyStatus("", false);
    deleteAccountConfirm.hidden = false;
    deleteAccountBtn.hidden = true;
    deleteAccountPassword.value = "";
    deleteAccountPassword.focus();
  }

  function closeDeleteConfirm() {
    deleteAccountConfirm.hidden = true;
    deleteAccountBtn.hidden = false;
    deleteAccountBtn.disabled = false;
    confirmDeleteAccountBtn.disabled = false;
    cancelDeleteAccountBtn.disabled = false;
    deleteAccountPassword.value = "";
    setPrivacyStatus("", false);
  }

  async function deleteMyAccount() {
    const password = deleteAccountPassword.value;
    if (!password) {
      setPrivacyStatus("未输入密码，账号未删除。", true);
      deleteAccountPassword.focus();
      return;
    }
    confirmDeleteAccountBtn.disabled = true;
    cancelDeleteAccountBtn.disabled = true;
    setPrivacyStatus("正在删除账号…", false);
    try {
      const response = await fetch("/api/me", {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });
      const data = await response.json().catch(() => null);
      if (response.status !== 204) {
        throw new Error(errorDetail(data, "删除失败，请稍后再试。"));
      }
      if (window.fridgechefAuth) window.fridgechefAuth.clear();
      setPrivacyStatus("账号已删除。即将返回登录页。", false);
      window.setTimeout(() => window.location.assign("/ui"), 800);
    } catch (error) {
      confirmDeleteAccountBtn.disabled = false;
      cancelDeleteAccountBtn.disabled = false;
      setPrivacyStatus(error.message || "删除失败，请稍后再试。", true);
    }
  }

  function setMemoryStatus(message, isError) {
    memoryStatus.textContent = message;
    memoryStatus.style.color = isError ? "#8f2c22" : "";
  }

  function renderMemoryItem(item) {
    const li = document.createElement("li");
    li.className = "memory-item";
    const text = document.createElement("span");
    text.className = "memory-text";
    text.textContent = "[" + (item.kind_label || "事实") + "] " + item.content;
    const del = document.createElement("button");
    del.type = "button";
    del.className = "ghost-button memory-action";
    del.textContent = "删除";
    del.addEventListener("click", async () => {
      try {
        const response = await fetch("/api/memory/" + item.id, { method: "DELETE" });
        if (!response.ok) throw new Error("delete failed");
        setMemoryStatus("已删除这条记忆。", false);
        await loadMemory();
      } catch (_error) {
        setMemoryStatus("删除失败，请稍后再试。", true);
      }
    });
    li.appendChild(text);
    li.appendChild(del);
    return li;
  }

  function setConsentStatus(message, isError) {
    sensitiveConsentStatus.textContent = message;
    sensitiveConsentStatus.style.color = isError ? "#8f2c22" : "";
  }

  async function loadSensitiveConsent() {
    if (!sensitiveConsentToggle) return;
    try {
      const response = await fetch("/api/consent/sensitive");
      if (response.status === 401) return;
      if (!response.ok) throw new Error("consent unavailable");
      const data = await response.json();
      sensitiveConsentToggle.checked = Boolean(data.granted);
      setConsentStatus(
        data.granted ? "已单独同意（" + data.policy_version + "）" : "尚未同意；请先阅读说明再勾选保存。",
        false,
      );
    } catch (_error) {
      setConsentStatus("同意状态暂时读不到，请稍后再试。", true);
    }
  }

  async function saveSensitiveConsentState() {
    if (!saveSensitiveConsent) return;
    saveSensitiveConsent.disabled = true;
    try {
      const response = await fetch("/api/consent/sensitive", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ granted: Boolean(sensitiveConsentToggle.checked) }),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) throw new Error(errorDetail(data, "同意状态没有保存成功。"));
      setConsentStatus(
        data.granted ? "已记录单独同意。你可以随时撤回。" : "已撤回同意（不影响撤回前的处理）。",
        false,
      );
      await loadSensitiveConsent();
    } catch (error) {
      setConsentStatus(error.message || "同意状态没有保存成功。", true);
    } finally {
      saveSensitiveConsent.disabled = false;
    }
  }

  async function loadMemory() {
    if (!memoryList) return;
    try {
      const response = await fetch("/api/memory");
      if (response.status === 401) return;
      if (!response.ok) throw new Error("memory unavailable");
      const data = await response.json();
      const items = data.items || [];
      memoryList.textContent = "";
      items.forEach((item) => memoryList.appendChild(renderMemoryItem(item)));
      memoryEmpty.hidden = items.length > 0;
      if (memoryEnabledToggle) memoryEnabledToggle.checked = data.enabled !== false;
    } catch (_error) {
      setMemoryStatus("长期记忆暂时读不到，请稍后再试。", true);
    }
  }

  async function updateMemoryEnabled() {
    if (!memoryEnabledToggle) return;
    const enabled = Boolean(memoryEnabledToggle.checked);
    memoryEnabledToggle.disabled = true;
    try {
      const response = await fetch("/api/memory/settings", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled }),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) throw new Error(errorDetail(data, "记忆开关没有保存成功。"));
      memoryEnabledToggle.checked = Boolean(data.enabled);
      setMemoryStatus(
        data.enabled
          ? "自动记忆已开启：在聊天里自然说起长期偏好就会自动记住。"
          : "自动记忆已关闭：不再自动写入或引用记忆，已有条目仍保留。",
        false,
      );
    } catch (error) {
      memoryEnabledToggle.checked = !enabled;
      setMemoryStatus(error.message || "记忆开关没有保存成功。", true);
    } finally {
      memoryEnabledToggle.disabled = false;
    }
  }

  async function loadProteinPreference() {
    if (!preferHighQualityProteinToggle) return;
    try {
      const response = await fetch("/api/me/preferences");
      if (response.status === 401) return;
      if (!response.ok) throw new Error("preferences unavailable");
      const data = await response.json();
      preferHighQualityProteinToggle.checked = data.prefer_high_quality_protein !== false;
    } catch (_error) {
      if (proteinPrefStatus) {
        proteinPrefStatus.textContent = "推荐偏好暂时读不到，请稍后再试。";
        proteinPrefStatus.style.color = "#8f2c22";
      }
    }
  }

  async function updateProteinPreference() {
    if (!preferHighQualityProteinToggle) return;
    const enabled = Boolean(preferHighQualityProteinToggle.checked);
    preferHighQualityProteinToggle.disabled = true;
    try {
      const response = await fetch("/api/me/preferences", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prefer_high_quality_protein: enabled }),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) throw new Error(errorDetail(data, "推荐偏好没有保存成功。"));
      preferHighQualityProteinToggle.checked = Boolean(data.prefer_high_quality_protein);
      if (proteinPrefStatus) {
        proteinPrefStatus.textContent = data.prefer_high_quality_protein
          ? "优质蛋白优先已开启：同等条件下会优先推荐并标注优质蛋白菜。"
          : "优质蛋白优先已关闭：不再加蛋白排序分或显示优质蛋白优先标识。";
        proteinPrefStatus.style.color = "";
      }
    } catch (error) {
      preferHighQualityProteinToggle.checked = !enabled;
      if (proteinPrefStatus) {
        proteinPrefStatus.textContent = error.message || "推荐偏好没有保存成功。";
        proteinPrefStatus.style.color = "#8f2c22";
      }
    } finally {
      preferHighQualityProteinToggle.disabled = false;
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
  if (profileNameForm) profileNameForm.addEventListener("submit", saveProfileName);
  exportDataBtn.addEventListener("click", exportMyData);
  deleteAccountBtn.addEventListener("click", openDeleteConfirm);
  cancelDeleteAccountBtn.addEventListener("click", closeDeleteConfirm);
  confirmDeleteAccountBtn.addEventListener("click", deleteMyAccount);
  deleteAccountPassword.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      deleteMyAccount();
    } else if (event.key === "Escape") {
      closeDeleteConfirm();
    }
  });
  if (memoryEnabledToggle) memoryEnabledToggle.addEventListener("change", updateMemoryEnabled);
  if (preferHighQualityProteinToggle) {
    preferHighQualityProteinToggle.addEventListener("change", updateProteinPreference);
  }
  if (saveSensitiveConsent) {
    saveSensitiveConsent.addEventListener("click", saveSensitiveConsentState);
  }

  window.addEventListener("storage", (event) => {
    if (event.key === SPEAK_KEY || event.key === VOLUME_KEY) syncVoiceControls();
    if (event.key === "fridgechef_font_scale" || event.key === "fridgechef_reduce_motion") {
      syncAppearanceControls();
    }
  });
  window.addEventListener("pageshow", () => {
    syncVoiceControls();
    syncAppearanceControls();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) syncVoiceControls();
  });

  syncLanguageControls();
  syncVoiceControls();
  syncAppearanceControls();
  loadProfileHome();
  loadSensitiveConsent();
  loadMemory();
  loadProteinPreference();
})();
