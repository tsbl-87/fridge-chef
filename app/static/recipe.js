(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const TOKEN_KEY = "fridgechef_token";
  const token = localStorage.getItem(TOKEN_KEY) || "";

  const recipeLoading = $("recipeLoading");
  const recipeError = $("recipeError");
  const recipeContent = $("recipeContent");
  const recipeTitle = $("recipeTitle");
  const recipeDescription = $("recipeDescription");
  const logMealLink = $("logMealLink");
  const recipeMeta = $("recipeMeta");
  const recipeNutritionNote = $("recipeNutritionNote");
  const favoriteBtn = $("favoriteBtn");
  const favoriteStatus = $("favoriteStatus");
  const ingredientList = $("ingredientList");
  const stepsList = $("stepsList");
  const startBtn = $("startBtn");
  const pauseBtn = $("pauseBtn");
  const nextBtn = $("nextBtn");
  const ttsStatus = $("ttsStatus");
  const cookingForm = $("cookingForm");
  const cookingStep = $("cookingStep");
  const cookingQuestion = $("cookingQuestion");
  const cookingAsk = $("cookingAsk");
  const cookingQuick = $("cookingQuick");
  const cookingStatus = $("cookingStatus");
  const cookingAnswer = $("cookingAnswer");
  const cookingTimerStatus = $("cookingTimerStatus");
  const cookingGuide = $("cookingGuide");
  const cookingSafety = $("cookingSafety");

  let steps = [];
  let stepEls = [];
  let currentIndex = 0;
  let state = "idle";
  let speechToken = 0;
  let currentUtterance = null;
  let currentRecipeId = null;
  let isFavorite = false;
  let cookingTimerId = null;
  let cookingTimerButton = null;

  const synth = window.speechSynthesis;
  const SpeechUtterance = window.SpeechSynthesisUtterance;
  const supportsTTS = Boolean(synth) && typeof SpeechUtterance === "function";
  const SPEAK_KEY = "fridgechef_auto_speak";
  const VOLUME_KEY = "fridgechef_tts_volume";
  let ttsEnabled = localStorage.getItem(SPEAK_KEY) !== "0";
  let ttsVolume = readVoiceVolume();

  function readVoiceVolume() {
    const raw = localStorage.getItem(VOLUME_KEY);
    if (raw === null || raw === "") return 1;
    const stored = Number(raw);
    if (!Number.isFinite(stored)) return 1;
    return Math.min(1, Math.max(0, stored / 100));
  }

  function readError(data, fallback) {
    if (!data) return fallback;
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) {
      return data.detail.map((item) => item.msg || String(item)).join("；");
    }
    if (typeof data.message === "string") return data.message;
    return fallback;
  }

  function showError(message) {
    recipeLoading.hidden = true;
    recipeError.textContent = message;
    recipeError.hidden = false;
  }

  function setTtsStatus(message) {
    ttsStatus.textContent = message || "";
  }

  function getRecipeId() {
    const match = window.location.pathname.match(/\/ui\/recipe\/(\d+)\/?$/);
    return match ? Number(match[1]) : null;
  }

  function difficultyLabel(value) {
    if (value === "easy") return "简单";
    if (value === "medium") return "中等";
    return value || "";
  }

  function nutritionNote(recipe) {
    const calories = Number(recipe.calories_kcal) || 0;
    if (!calories) return "";
    const parts = [];
    if (recipe.protein_g !== null && recipe.protein_g !== undefined) {
      parts.push("蛋白质供能约 " + Math.round(Number(recipe.protein_g) * 4 / calories * 100) + "%");
    }
    if (recipe.carbs_g !== null && recipe.carbs_g !== undefined) {
      parts.push("碳水约 " + Math.round(Number(recipe.carbs_g) * 4 / calories * 100) + "%");
    }
    if (recipe.fat_g !== null && recipe.fat_g !== undefined) {
      parts.push("脂肪约 " + Math.round(Number(recipe.fat_g) * 9 / calories * 100) + "%");
    }
    return parts.length ? "营养特点（估算）：" + parts.join("，") + "。" : "";
  }

  function renderRecipe(recipe) {
    document.title = (recipe.title || "菜谱") + " · FridgeChef";
    recipeTitle.textContent = recipe.title || "未命名菜谱";
    recipeDescription.textContent = recipe.description || "";
    recipeDescription.hidden = !recipe.description;
    logMealLink.href = "/ui/progress?recipe=" + encodeURIComponent(recipe.id);
    logMealLink.hidden = false;

    const metaItems = [
      String(recipe.time_minutes) + " 分钟",
      "难度：" + difficultyLabel(recipe.difficulty),
      "每份约 " + recipe.calories_kcal + " kcal",
      "蛋白质 " + recipe.protein_g + " g / 份",
    ];
    recipeMeta.textContent = "";
    for (const item of metaItems) {
      const li = document.createElement("li");
      li.textContent = item;
      recipeMeta.appendChild(li);
    }
    recipeNutritionNote.textContent = nutritionNote(recipe);
    recipeNutritionNote.hidden = !recipeNutritionNote.textContent;
    if (recipe.servings) {
      const li = document.createElement("li");
      li.textContent = "约 " + recipe.servings + " 人份";
      recipeMeta.appendChild(li);
    }

    ingredientList.textContent = "";
    for (const ing of recipe.ingredients || []) {
      const li = document.createElement("li");
      const amount = [ing.amount, ing.unit].filter(Boolean).join("");
      li.textContent = [ing.name, amount].filter(Boolean).join(" ");
      ingredientList.appendChild(li);
    }

    steps = Array.isArray(recipe.steps) ? recipe.steps : [];
    stepsList.textContent = "";
    stepEls = [];
    steps.forEach((step, index) => {
      const li = document.createElement("li");
      li.className = "step-item";
      li.id = "step-" + (index + 1);
      const number = document.createElement("span");
      number.className = "step-number";
      number.textContent = String(index + 1) + ".";
      const text = document.createElement("span");
      text.textContent = step;
      li.appendChild(number);
      li.appendChild(text);
      stepsList.appendChild(li);
      stepEls.push(li);
    });
  }

  function stopCookingTimer() {
    if (cookingTimerId !== null) {
      window.clearInterval(cookingTimerId);
      cookingTimerId = null;
    }
    if (cookingTimerButton) {
      cookingTimerButton.disabled = false;
      cookingTimerButton.textContent = cookingTimerButton.dataset.timerLabel || "开始计时";
      cookingTimerButton = null;
    }
  }

  function startCookingTimer(button, timer, stepIndex) {
    stopCookingTimer();
    const seconds = Number(timer.seconds);
    if (!Number.isFinite(seconds) || seconds <= 0) return;
    cookingTimerButton = button;
    button.disabled = true;
    button.textContent = "计时中…";
    const end = Date.now() + seconds * 1000;
    const label = timer.label || (seconds + " 秒");
    const tick = () => {
      const remaining = Math.max(0, Math.ceil((end - Date.now()) / 1000));
      if (remaining <= 0) {
        window.clearInterval(cookingTimerId);
        cookingTimerId = null;
        button.disabled = false;
        button.textContent = button.dataset.timerLabel || "开始计时";
        cookingTimerButton = null;
        cookingTimerStatus.textContent =
          "第 " + stepIndex + " 步计时结束（" + label + "）。" + (timer.note || "检查火候和熟度，再决定要不要继续。");
        return;
      }
      button.textContent = "还剩 " + Math.floor(remaining / 60) + ":" + String(remaining % 60).padStart(2, "0");
      cookingTimerStatus.textContent = "第 " + stepIndex + " 步正在计时：" + label + "，还剩 " + remaining + " 秒。";
    };
    cookingTimerId = window.setInterval(tick, 250);
    tick();
  }

  function renderCookingGuide(guide) {
    cookingStep.textContent = "";
    for (const step of guide.steps || []) {
      const option = document.createElement("option");
      option.value = String(step.index);
      const preview = step.text.length > 26 ? step.text.slice(0, 26) + "…" : step.text;
      option.textContent = "第 " + step.index + " 步：" + preview;
      cookingStep.appendChild(option);
    }
    cookingQuick.textContent = "";
    for (const question of guide.quick_questions || []) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "cooking-question-chip";
      chip.textContent = question;
      chip.addEventListener("click", () => askCookingQuestion(question));
      cookingQuick.appendChild(chip);
    }
    cookingGuide.textContent = "";
    for (const step of guide.steps || []) {
      const hasTimers = Array.isArray(step.timers) && step.timers.length > 0;
      const hasTips = Array.isArray(step.tips) && step.tips.length > 0;
      const hasPitfalls = Array.isArray(step.pitfalls) && step.pitfalls.length > 0;
      if (!hasTimers && !hasTips && !hasPitfalls) continue;
      const block = document.createElement("div");
      block.className = "cooking-guide-step";
      const head = document.createElement("p");
      head.className = "cooking-guide-head";
      head.textContent = "第 " + step.index + " 步";
      block.appendChild(head);
      if (hasTimers) {
        for (const timer of step.timers) {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "cooking-timer-button";
          button.dataset.timerLabel = "开始计时 · " + timer.label;
          button.textContent = button.dataset.timerLabel;
          button.addEventListener("click", () => startCookingTimer(button, timer, step.index));
          block.appendChild(button);
        }
      }
      for (const tip of step.tips || []) {
        const line = document.createElement("p");
        line.className = "cooking-tip";
        line.textContent = "提示：" + tip;
        block.appendChild(line);
      }
      for (const pitfall of step.pitfalls || []) {
        const line = document.createElement("p");
        line.className = "cooking-pitfall";
        line.textContent = "常见踩坑：" + pitfall;
        block.appendChild(line);
      }
      cookingGuide.appendChild(block);
    }
    cookingSafety.textContent = guide.safety_note || "";
  }

  async function loadCookingGuide(recipeId) {
    try {
      const response = await fetch("/api/recipes/" + encodeURIComponent(recipeId) + "/cooking-guide", {
        headers: { Authorization: "Bearer " + token },
      });
      if (!response.ok) throw new Error("cooking guide unavailable");
      renderCookingGuide(await response.json());
    } catch (_error) {
      cookingStatus.textContent = "烹饪陪伴没加载出来，刷新后再试一次。";
    }
  }

  async function askCookingQuestion(questionText) {
    const question = String(questionText || "").trim();
    if (!question) {
      cookingStatus.textContent = "先写一句你遇到的问题，比如「第 2 步要多久？」";
      cookingQuestion.focus();
      return;
    }
    setCookingStatus("正在看这一步…");
    cookingAsk.disabled = true;
    try {
      const response = await fetch(
        "/api/recipes/" + encodeURIComponent(currentRecipeId) + "/cooking-ask",
        {
          method: "POST",
          headers: {
            Authorization: "Bearer " + token,
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            question,
            step_index: Number(cookingStep.value) || null,
          }),
        },
      );
      if (response.status === 401) {
        setCookingStatus("登录已过期，请返回聊天页重新登录。", "error");
        return;
      }
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        setCookingStatus(readError(data, "这句没问到，请稍后再试。"), "error");
        return;
      }
      cookingAnswer.textContent = data.answer || "我没听明白，换个说法再试试。";
      cookingAnswer.hidden = false;
      if (data.step_index && cookingStep.querySelector('option[value="' + data.step_index + '"]')) {
        cookingStep.value = String(data.step_index);
      }
      setCookingStatus("");
    } catch (_error) {
      setCookingStatus("网络开小差了，这句没问到，请稍后再试。", "error");
    } finally {
      cookingAsk.disabled = false;
    }
  }

  function setCookingStatus(message, kind) {
    cookingStatus.textContent = message || "";
    cookingStatus.classList.toggle("is-error", kind === "error");
  }

  function setFavoriteStatus(message, kind) {
    favoriteStatus.textContent = message || "";
    favoriteStatus.classList.toggle("is-error", kind === "error");
    favoriteStatus.classList.toggle("is-success", kind === "success");
  }

  function setFavoriteState(value) {
    isFavorite = value;
    favoriteBtn.textContent = value ? "已收藏" : "收藏";
    favoriteBtn.setAttribute("aria-pressed", value ? "true" : "false");
  }

  async function loadFavoriteState(recipeId) {
    currentRecipeId = recipeId;
    favoriteBtn.hidden = false;
    favoriteBtn.disabled = true;
    try {
      const response = await fetch("/api/recipes/favorites", {
        headers: { Authorization: "Bearer " + token },
      });
      if (!response.ok) return;
      const favorites = await response.json();
      setFavoriteState(Array.isArray(favorites) && favorites.some((item) => item.recipe_id === recipeId));
    } catch (_error) {
      // 收藏状态读不到时仍然允许用户点一次收藏重试。
    } finally {
      favoriteBtn.disabled = false;
    }
  }

  async function loadRecipe() {
    const recipeId = getRecipeId();
    if (!recipeId) {
      showError("菜谱编号不对，请返回聊天重新打开。");
      return;
    }
    if (!token) {
      showError("请先登录，再查看菜谱。");
      return;
    }
    try {
      const response = await fetch("/api/recipes/" + recipeId, {
        headers: { Authorization: "Bearer " + token },
      });
      if (response.status === 401) {
        showError("登录已过期，请返回聊天重新登录。");
        return;
      }
      if (!response.ok) {
        showError(response.status === 404 ? "菜谱不存在，或者不属于你。" : "菜谱加载失败，请稍后重试。");
        return;
      }
      const recipe = await response.json();
      renderRecipe(recipe);
      recipeLoading.hidden = true;
      recipeContent.hidden = false;
      void loadFavoriteState(recipeId);
      void loadCookingGuide(recipeId);
      state = "idle";
      syncControls();
      if (!supportsTTS) {
        setTtsStatus("这个浏览器不支持语音朗读，请直接看文字步骤。");
      } else if (!steps.length) {
        setTtsStatus("这道菜还没有步骤可以朗读。");
      } else if (!ttsEnabled) {
        setTtsStatus("语音播报已在设置里关闭，可在设置里打开。");
      } else {
        autoStartReadingIfEnabled();
      }
    } catch (_error) {
      showError("网络开小差了，菜谱加载失败，请稍后重试。");
    }
  }

  function highlightStep(index) {
    stepEls.forEach((el, i) => {
      const active = i === index;
      el.classList.toggle("is-reading", active);
      if (active) el.setAttribute("aria-current", "step");
      else el.removeAttribute("aria-current");
    });
  }

  function syncControls() {
    const active = state === "reading" || state === "paused";
    startBtn.disabled = !supportsTTS || !ttsEnabled || active || !steps.length;
    pauseBtn.disabled = !supportsTTS || !active;
    nextBtn.disabled = !supportsTTS || !active;
    pauseBtn.textContent = state === "paused" ? "继续" : "暂停";
    startBtn.textContent = state === "done" ? "重新朗读" : "开始朗读";
  }

  function finishReading() {
    speechToken += 1;
    if (supportsTTS) {
      try {
        synth.cancel();
      } catch (_error) {
        // 有些浏览器会在已经结束时抛错，忽略。
      }
    }
    state = "done";
    currentUtterance = null;
    highlightStep(-1);
    setTtsStatus("做完了");
    syncControls();
  }

  function speakStep(index) {
    if (!supportsTTS || !ttsEnabled || index < 0 || index >= steps.length) return;
    speechToken += 1;
    const tokenForThisStep = speechToken;
    try {
      synth.cancel();
    } catch (_error) {
      // 还没有在播放时 cancel 可能抛错。
    }
    currentIndex = index;
    state = "reading";
    highlightStep(index);
    syncControls();
    setTtsStatus("正在准备第 " + (index + 1) + " / " + steps.length + " 步…");

    const utterance = new SpeechUtterance("第 " + (index + 1) + " 步：" + steps[index]);
    utterance.lang = "zh-CN";
    utterance.rate = 1;
    utterance.pitch = 1;
    utterance.volume = ttsVolume;
    utterance.onstart = () => {
      if (tokenForThisStep !== speechToken) return;
      setTtsStatus("正在朗读第 " + (index + 1) + " / " + steps.length + " 步");
    };
    utterance.onend = () => {
      if (tokenForThisStep !== speechToken) return;
      if (state !== "reading") return;
      if (currentIndex >= steps.length - 1) finishReading();
      else speakStep(currentIndex + 1);
    };
    utterance.onerror = (event) => {
      if (tokenForThisStep !== speechToken) return;
      if (event.error === "interrupted" || event.error === "canceled") return;
      state = "idle";
      currentUtterance = null;
      setTtsStatus("朗读出错了，可以重试，也可以直接看文字步骤。");
      syncControls();
    };
    currentUtterance = utterance;
    try {
      synth.speak(utterance);
    } catch (_error) {
      state = "idle";
      currentUtterance = null;
      setTtsStatus("朗读出错了，可以重试，也可以直接看文字步骤。");
      syncControls();
    }
  }

  function startReading() {
    if (!supportsTTS || !steps.length || !ttsEnabled) return;
    speakStep(0);
  }

  function autoStartReadingIfEnabled() {
    if (!supportsTTS || !steps.length || !ttsEnabled || state !== "idle") return false;
    startReading();
    return true;
  }

  function togglePause() {
    if (!supportsTTS) return;
    if (state === "reading") {
      try {
        synth.pause();
      } catch (_error) {
        return;
      }
      state = "paused";
      setTtsStatus("已暂停，当前第 " + (currentIndex + 1) + " 步。点继续接着读。");
      syncControls();
    } else if (state === "paused") {
      try {
        synth.resume();
      } catch (_error) {
        return;
      }
      state = "reading";
      setTtsStatus("正在朗读第 " + (currentIndex + 1) + " / " + steps.length + " 步");
      syncControls();
    }
  }

  function nextStep() {
    if (state !== "reading" && state !== "paused") return;
    if (currentIndex >= steps.length - 1) {
      finishReading();
      return;
    }
    speakStep(currentIndex + 1);
  }

  startBtn.addEventListener("click", startReading);
  pauseBtn.addEventListener("click", togglePause);
  nextBtn.addEventListener("click", nextStep);
  cookingForm.addEventListener("submit", (event) => {
    event.preventDefault();
    askCookingQuestion(cookingQuestion.value);
  });
  favoriteBtn.addEventListener("click", async () => {
    if (!currentRecipeId) return;
    setFavoriteStatus("", "");
    favoriteBtn.disabled = true;
    try {
      const response = await fetch(
        "/api/recipes/" + encodeURIComponent(currentRecipeId) + "/favorite",
        {
          method: "POST",
          headers: {
            Authorization: "Bearer " + token,
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ favorite: !isFavorite }),
        },
      );
      if (response.status === 401) {
        setFavoriteStatus("登录已过期，请返回聊天页重新登录。", "error");
        return;
      }
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        setFavoriteStatus(readError(data, "收藏没有成功，请稍后再试。"), "error");
        return;
      }
      setFavoriteState(Boolean(data.favorited));
      setFavoriteStatus(
        data.favorited ? "已收藏。可以到「我的收藏」写备注和分组。" : "已取消收藏。",
        "success",
      );
    } catch (_error) {
      setFavoriteStatus("网络开小差了，收藏没有成功。", "error");
    } finally {
      favoriteBtn.disabled = false;
    }
  });
  function syncTtsSettingsFromStorage() {
    const wasEnabled = ttsEnabled;
    ttsEnabled = localStorage.getItem(SPEAK_KEY) !== "0";
    ttsVolume = readVoiceVolume();
    if (!ttsEnabled && (state === "reading" || state === "paused")) {
      speechToken += 1;
      if (supportsTTS) {
        try {
          synth.cancel();
        } catch (_error) {
          // 页面里的朗读已经结束，忽略浏览器的 cancel 异常。
        }
      }
      state = "idle";
      currentUtterance = null;
      highlightStep(-1);
      setTtsStatus("语音播报已在设置里关闭，可在设置里打开。");
    }
    syncControls();
    if (!wasEnabled && ttsEnabled) autoStartReadingIfEnabled();
  }
  window.addEventListener("storage", (event) => {
    if (event.key === SPEAK_KEY || event.key === VOLUME_KEY) syncTtsSettingsFromStorage();
  });
  window.addEventListener("pageshow", () => {
    syncTtsSettingsFromStorage();
    autoStartReadingIfEnabled();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      syncTtsSettingsFromStorage();
      autoStartReadingIfEnabled();
    }
  });
  window.addEventListener("pagehide", () => {
    stopCookingTimer();
    if (supportsTTS) {
      try {
        synth.cancel();
      } catch (_error) {
        // 页面离开时不用再处理错误。
      }
    }
  });

  syncControls();
  loadRecipe();
})();
