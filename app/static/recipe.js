(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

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
  const cookingVoiceBtn = $("cookingVoiceBtn");
  const cookingVoiceStatus = $("cookingVoiceStatus");
  const kitchenCue = $("kitchenCue");
  const kitchenCueLabel = $("kitchenCueLabel");
  const kitchenCueText = $("kitchenCueText");
  const kitchenPrevBtn = $("kitchenPrevBtn");

  let steps = [];
  let stepEls = [];
  let currentIndex = 0;
  let state = "idle";
  let speechToken = 0;
  let _currentUtterance = null;
  let currentRecipeId = null;
  let isFavorite = false;
  let cookingTimerId = null;
  let cookingTimerButton = null;
  let cookingVoiceState = "idle";
  let cookingVoiceStream = null;
let cookingVoiceRecorder = null;
let cookingVoiceChunks = [];
let cookingVoiceRequestId = 0;
let cookingVoiceBackendMode = null;
let cookingBrowserSpeech = null;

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
    logMealLink.href = "/ui/health?tab=today&recipe=" + encodeURIComponent(recipe.id);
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
      const label = document.createElement("label");
      label.className = "ingredient-check";
      const box = document.createElement("input");
      box.type = "checkbox";
      box.className = "ingredient-checkbox";
      const name = document.createElement("span");
      name.className = "ingredient-name";
      name.textContent = ing.name || "";
      const amount = [ing.amount, ing.unit].filter(Boolean).join("");
      label.append(box, name);
      if (amount) {
        const amountEl = document.createElement("span");
        amountEl.className = "ingredient-amount";
        amountEl.textContent = amount;
        label.append(amountEl);
      }
      li.appendChild(label);
      ingredientList.appendChild(li);
    }

    steps = Array.isArray(recipe.steps) ? recipe.steps : [];
    const stepImages = Array.isArray(recipe.step_images) ? recipe.step_images : [];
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
      const imageUrl = typeof stepImages[index] === "string" ? stepImages[index].trim() : "";
      if (imageUrl.startsWith("/static/") || imageUrl.startsWith("https://")) {
        const figure = document.createElement("figure");
        figure.className = "step-figure";
        const image = document.createElement("img");
        image.src = imageUrl;
        image.alt = "第 " + (index + 1) + " 步图解";
        image.loading = "lazy";
        image.decoding = "async";
        figure.appendChild(image);
        li.classList.add("has-step-image");
        li.appendChild(figure);
      }
      stepsList.appendChild(li);
      stepEls.push(li);
    });
    syncKitchenCue();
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
    if (cookingStep.options.length) {
      cookingStep.value = String(Math.min(currentIndex + 1, cookingStep.options.length));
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
    syncKitchenCue();
  }

  function selectedCookingIndex() {
    const value = Number(cookingStep.value);
    if (!Number.isFinite(value) || value < 1) return Math.max(0, currentIndex);
    return Math.max(0, Math.min(steps.length - 1, value - 1));
  }

  function syncKitchenCue() {
    if (!kitchenCue || !kitchenCueLabel || !kitchenCueText) return;
    if (!steps.length) {
      kitchenCue.hidden = true;
      return;
    }
    const index = selectedCookingIndex();
    kitchenCue.hidden = false;
    kitchenCueLabel.textContent = "第 " + (index + 1) + " / " + steps.length + " 步";
    kitchenCueText.textContent = steps[index] || "";
    if (kitchenPrevBtn) kitchenPrevBtn.disabled = index <= 0;
  }

  function goToKitchenStep(index) {
    if (!steps.length) return;
    const target = Math.max(0, Math.min(steps.length - 1, index));
    cookingStep.value = String(target + 1);
    currentIndex = target;
    syncKitchenCue();
    if (supportsTTS && ttsEnabled) speakStep(target);
  }

  function setCookingVoiceStatus(message) {
    if (cookingVoiceStatus) cookingVoiceStatus.textContent = message || "";
  }

  function supportsCookingVoice() {
    return Boolean(
      navigator.mediaDevices
      && typeof navigator.mediaDevices.getUserMedia === "function"
      && typeof window.MediaRecorder !== "undefined"
      && (window.AudioContext || window.webkitAudioContext)
    );
  }

  function browserCookingSpeechAvailable() {
    return Boolean(
      window.FridgeChefBrowserSpeech
      && window.FridgeChefBrowserSpeech.isSupported()
    );
  }

  async function detectCookingVoiceBackend() {
    if (cookingVoiceBackendMode) return cookingVoiceBackendMode;
    try {
      const response = await fetch("/api/voice/status");
      if (response.ok) {
        const data = await response.json();
        cookingVoiceBackendMode = data.server_available ? "server" : "browser";
        return cookingVoiceBackendMode;
      }
    } catch (_error) {
      // 状态探测失败时按浏览器能力兜底；登录过期由实际请求处理。
    }
    return "browser";
  }

  function stopCookingVoiceStream(stream) {
    if (!stream || typeof stream.getTracks !== "function") return;
    stream.getTracks().forEach((track) => {
      try {
        track.stop();
      } catch (_error) {
        // 已经停止的音轨不需要再处理。
      }
    });
  }

  function audioBufferToWav(audioBuffer, targetRate = 16000) {
    const input = audioBuffer.getChannelData(0);
    const sourceRate = audioBuffer.sampleRate || targetRate;
    const ratio = sourceRate / targetRate;
    const length = Math.max(1, Math.ceil(input.length / ratio));
    const pcm = new Int16Array(length);
    for (let i = 0; i < length; i += 1) {
      const position = i * ratio;
      const index = Math.floor(position);
      const fraction = position - index;
      const first = input[index] || 0;
      const second = input[index + 1] !== undefined ? input[index + 1] : first;
      const sample = Math.max(-1, Math.min(1, first + (second - first) * fraction));
      pcm[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
    }
    const buffer = new ArrayBuffer(44 + pcm.length * 2);
    const view = new DataView(buffer);
    const writeText = (offset, text) => {
      for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i));
    };
    writeText(0, "RIFF");
    view.setUint32(4, 36 + pcm.length * 2, true);
    writeText(8, "WAVE");
    writeText(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, targetRate, true);
    view.setUint32(28, targetRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeText(36, "data");
    view.setUint32(40, pcm.length * 2, true);
    pcm.forEach((sample, index) => view.setInt16(44 + index * 2, sample, true));
    return new Blob([view], { type: "audio/wav" });
  }

  async function encodeCookingBlobToWav(blob) {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) throw new Error("audio context unavailable");
    const context = new AudioContextClass();
    try {
      const audioBuffer = await context.decodeAudioData(await blob.arrayBuffer());
      return audioBufferToWav(audioBuffer, 16000);
    } finally {
      try {
        await context.close();
      } catch (_error) {
        // 某些浏览器不能手动关闭；本次转码结束后会自行回收。
      }
    }
  }

  function updateCookingVoiceUi() {
    if (!cookingVoiceBtn) return;
    const recording = cookingVoiceState === "recording";
    cookingVoiceBtn.classList.toggle("is-listening", recording);
    cookingVoiceBtn.setAttribute("aria-pressed", String(recording));
    cookingVoiceBtn.disabled = ["starting", "transcribing", "asking"].includes(cookingVoiceState);
    if (cookingVoiceState === "starting") cookingVoiceBtn.textContent = "正在打开麦克风…";
    else if (cookingVoiceState === "recording") cookingVoiceBtn.textContent = "正在听…点一下结束";
    else if (cookingVoiceState === "transcribing") cookingVoiceBtn.textContent = "正在识别…";
    else if (cookingVoiceState === "asking") cookingVoiceBtn.textContent = "正在等回答…";
    else cookingVoiceBtn.textContent = "点一下，说问题";
  }

  function stopStepSpeechForVoice() {
    if (state !== "reading" && state !== "paused") return;
    speechToken += 1;
    if (supportsTTS) {
      try {
        synth.cancel();
      } catch (_error) {
        // 还没有在播放时 cancel 可能抛错。
      }
    }
    state = "idle";
    _currentUtterance = null;
    syncControls();
    setTtsStatus("语音提问时已暂停步骤朗读。");
  }

  function speakCookingAnswer(text) {
    if (!supportsTTS || !ttsEnabled || !text) return false;
    speechToken += 1;
    try {
      synth.cancel();
    } catch (_error) {
      // 还没有在播放时 cancel 可能抛错。
    }
    state = "idle";
    _currentUtterance = null;
    syncControls();
    const utterance = new SpeechUtterance("回答：" + text);
    utterance.lang = "zh-CN";
    utterance.rate = 1;
    utterance.pitch = 1;
    utterance.volume = ttsVolume;
    if (window.fridgechefVoice) window.fridgechefVoice.apply(utterance);
    const tokenForAnswer = speechToken;
    utterance.onstart = () => {
      if (tokenForAnswer === speechToken) setTtsStatus("正在朗读回答…");
    };
    utterance.onend = () => {
      if (tokenForAnswer === speechToken) setTtsStatus("回答读完，可以继续问或接着朗读步骤。");
    };
    utterance.onerror = (event) => {
      if (tokenForAnswer !== speechToken) return;
      if (event.error === "interrupted" || event.error === "canceled") return;
      setTtsStatus("回答朗读失败，可以看上面的文字。");
    };
    _currentUtterance = utterance;
    setTtsStatus("正在朗读回答…");
    try {
      synth.speak(utterance);
      return true;
    } catch (_error) {
      _currentUtterance = null;
      setTtsStatus("回答朗读失败，可以看上面的文字。");
      return false;
    }
  }

  async function submitCookingVoiceText(text, requestId) {
    if (requestId !== cookingVoiceRequestId) return;
    const clean = String(text || "").trim();
    if (!clean) {
      cookingVoiceState = "idle";
      updateCookingVoiceUi();
      setCookingVoiceStatus("没有听清，再点一下说一次，或直接打字。");
      return;
    }
    cookingQuestion.value = clean;
    cookingVoiceState = "asking";
    updateCookingVoiceUi();
    setCookingVoiceStatus("听到：" + clean + "。正在问这一步…");
    try {
      await askCookingQuestion(clean);
      const hasAnswer = !cookingAnswer.hidden && cookingAnswer.textContent.trim().length > 0;
      if (hasAnswer && speakCookingAnswer(cookingAnswer.textContent.trim())) {
        setCookingVoiceStatus("回答已念出，可以接着做，或再点一下继续问。");
      } else if (hasAnswer) {
        setCookingVoiceStatus("回答在上方；语音播报已关闭，可在设置里打开。");
      } else {
        setCookingVoiceStatus("这句没问到，稍后再点一下试试，或用文字问。");
      }
    } catch (_error) {
      if (requestId !== cookingVoiceRequestId) return;
      setCookingVoiceStatus("语音提问失败，请重试或用文字问。");
    } finally {
      if (requestId === cookingVoiceRequestId) {
        cookingVoiceState = "idle";
        updateCookingVoiceUi();
      }
    }
  }

  async function handleCookingVoiceStop(requestId) {
    const captured = cookingVoiceChunks.slice();
    cookingVoiceChunks = [];
    if (cookingVoiceStream) {
      stopCookingVoiceStream(cookingVoiceStream);
      cookingVoiceStream = null;
    }
    cookingVoiceRecorder = null;
    if (requestId !== cookingVoiceRequestId) return;
    if (!captured.length) {
      cookingVoiceState = "idle";
      updateCookingVoiceUi();
      setCookingVoiceStatus("没有听清，再点一下说一次，或直接打字。");
      return;
    }
    try {
      const wav = await encodeCookingBlobToWav(new Blob(captured, { type: "audio/webm" }));
      if (requestId !== cookingVoiceRequestId) return;
      const response = await fetch("/api/voice/transcribe", {
        method: "POST",
        headers: { "Content-Type": "audio/wav" },
        body: wav,
      });
      if (requestId !== cookingVoiceRequestId) return;
      const data = await response.json().catch(() => ({}));
      if (response.status === 401) {
        cookingVoiceState = "idle";
        updateCookingVoiceUi();
        setCookingVoiceStatus("登录已过期，请返回聊天页重新登录。");
        return;
      }
      if (!response.ok) {
        cookingVoiceState = "idle";
        updateCookingVoiceUi();
        setCookingVoiceStatus(readError(data, "语音识别失败，请重试或用文字问。"));
        return;
      }
      await submitCookingVoiceText(data.text, requestId);
    } catch (_error) {
      if (requestId !== cookingVoiceRequestId) return;
      cookingVoiceState = "idle";
      updateCookingVoiceUi();
      setCookingVoiceStatus("语音提问失败，请重试或用文字问。");
    }
  }

  async function startCookingVoice() {
    if (cookingVoiceState !== "idle") return;
    stopStepSpeechForVoice();
    const requestId = ++cookingVoiceRequestId;
    cookingVoiceState = "starting";
    updateCookingVoiceUi();
    setCookingVoiceStatus("正在准备语音识别…");
    const backend = await detectCookingVoiceBackend();
    if (requestId !== cookingVoiceRequestId) return;
    if (backend === "browser") {
      if (!browserCookingSpeechAvailable()) {
        cookingVoiceState = "idle";
        updateCookingVoiceUi();
        setCookingVoiceStatus("当前浏览器不支持在线语音识别，请用最新版 Chrome / Edge，或直接用文字问。");
        return;
      }
      try {
        cookingBrowserSpeech = window.FridgeChefBrowserSpeech.start({
          lang: "zh-CN",
          onInterim: (finalText, interim) => {
            if (requestId !== cookingVoiceRequestId) return;
            const heard = String(interim || finalText || "").trim();
            if (heard) setCookingVoiceStatus("正在听…" + heard);
          },
          onResult: (text) => {
            if (requestId !== cookingVoiceRequestId) return;
            cookingBrowserSpeech = null;
            void submitCookingVoiceText(text, requestId);
          },
          onError: (error) => {
            if (requestId !== cookingVoiceRequestId) return;
            cookingBrowserSpeech = null;
            cookingVoiceState = "idle";
            updateCookingVoiceUi();
            setCookingVoiceStatus((error && error.message) || "浏览器语音识别失败，请用文字问。");
          },
          onEnd: () => {
            if (cookingBrowserSpeech) {
              cookingBrowserSpeech = null;
              if (cookingVoiceState === "recording") {
                cookingVoiceState = "idle";
                updateCookingVoiceUi();
                setCookingVoiceStatus("没有听清，再点一下说一次，或直接打字。");
              }
            }
          },
        });
      } catch (_error) {
        cookingBrowserSpeech = null;
        cookingVoiceState = "idle";
        updateCookingVoiceUi();
        setCookingVoiceStatus("浏览器语音识别启动失败，请用文字问。");
        return;
      }
      cookingVoiceState = "recording";
      updateCookingVoiceUi();
      setCookingVoiceStatus("正在听（浏览器语音识别，需联网）…点一下结束。");
      return;
    }
    if (!supportsCookingVoice()) {
      cookingVoiceState = "idle";
      updateCookingVoiceUi();
      setCookingVoiceStatus("这个浏览器不能录音，请用下方文字问。");
      return;
    }
    setCookingVoiceStatus("正在打开麦克风…");
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (_error) {
      if (requestId !== cookingVoiceRequestId) return;
      cookingVoiceState = "idle";
      updateCookingVoiceUi();
      setCookingVoiceStatus("麦克风不可用，请用下方文字问。");
      return;
    }
    if (requestId !== cookingVoiceRequestId) {
      stopCookingVoiceStream(stream);
      return;
    }
    cookingVoiceStream = stream;
    cookingVoiceChunks = [];
    let recorder;
    try {
      recorder = new MediaRecorder(stream);
    } catch (_error) {
      stopCookingVoiceStream(stream);
      cookingVoiceStream = null;
      cookingVoiceState = "idle";
      updateCookingVoiceUi();
      setCookingVoiceStatus("麦克风不可用，请用下方文字问。");
      return;
    }
    cookingVoiceRecorder = recorder;
    recorder.ondataavailable = (event) => {
      if (event.data && event.data.size) cookingVoiceChunks.push(event.data);
    };
    recorder.onstop = () => {
      void handleCookingVoiceStop(requestId);
    };
    try {
      recorder.start();
    } catch (_error) {
      cookingVoiceRecorder = null;
      stopCookingVoiceStream(stream);
      cookingVoiceStream = null;
      cookingVoiceState = "idle";
      updateCookingVoiceUi();
      setCookingVoiceStatus("麦克风不可用，请用下方文字问。");
      return;
    }
    cookingVoiceState = "recording";
    updateCookingVoiceUi();
    setCookingVoiceStatus("正在听，点一下结束。");
  }

  function toggleCookingVoice() {
    if (cookingVoiceState === "idle") {
      void startCookingVoice();
      return;
    }
    if (cookingVoiceState !== "recording") return;
    cookingVoiceState = "transcribing";
    updateCookingVoiceUi();
    setCookingVoiceStatus("正在转成文字…");
    if (cookingBrowserSpeech) {
      try {
        cookingBrowserSpeech.stop();
      } catch (_error) {
        cookingBrowserSpeech = null;
        cookingVoiceState = "idle";
        updateCookingVoiceUi();
        setCookingVoiceStatus("语音提问失败，请重试或用文字问。");
      }
      return;
    }
    if (!cookingVoiceRecorder) {
      cookingVoiceState = "idle";
      updateCookingVoiceUi();
      setCookingVoiceStatus("语音提问失败，请重试或用文字问。");
      return;
    }
    try {
      cookingVoiceRecorder.stop();
    } catch (_error) {
      cookingVoiceRecorder = null;
      if (cookingVoiceStream) {
        stopCookingVoiceStream(cookingVoiceStream);
        cookingVoiceStream = null;
      }
      cookingVoiceState = "idle";
      updateCookingVoiceUi();
      setCookingVoiceStatus("语音提问失败，请重试或用文字问。");
    }
  }

  function cancelCookingVoice() {
    cookingVoiceRequestId += 1;
    if (cookingBrowserSpeech) {
      cookingBrowserSpeech.abort();
      cookingBrowserSpeech = null;
    }
    if (cookingVoiceRecorder) {
      cookingVoiceRecorder.onstop = null;
      try {
        if (cookingVoiceRecorder.state !== "inactive") cookingVoiceRecorder.stop();
      } catch (_error) {
        // 页面退出时不需要再处理录音。
      }
      cookingVoiceRecorder = null;
    }
    if (cookingVoiceStream) {
      stopCookingVoiceStream(cookingVoiceStream);
      cookingVoiceStream = null;
    }
    cookingVoiceState = "idle";
  }

  async function loadCookingGuide(recipeId) {
    try {
      const response = await fetch("/api/recipes/" + encodeURIComponent(recipeId) + "/cooking-guide", {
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
        syncKitchenCue();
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
    try {
      const response = await fetch("/api/recipes/" + recipeId, {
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
    syncKitchenCue();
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
    _currentUtterance = null;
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
    if (cookingStep.options.length > index) {
      cookingStep.value = String(index + 1);
    }
    state = "reading";
    highlightStep(index);
    syncControls();
    setTtsStatus("正在准备第 " + (index + 1) + " / " + steps.length + " 步…");

    const utterance = new SpeechUtterance("第 " + (index + 1) + " 步：" + steps[index]);
    utterance.lang = "zh-CN";
    utterance.rate = 1;
    utterance.pitch = 1;
    utterance.volume = ttsVolume;
    if (window.fridgechefVoice) window.fridgechefVoice.apply(utterance);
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
      _currentUtterance = null;
      setTtsStatus("朗读出错了，可以重试，也可以直接看文字步骤。");
      syncControls();
    };
    _currentUtterance = utterance;
    try {
      synth.speak(utterance);
    } catch (_error) {
      state = "idle";
      _currentUtterance = null;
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
  cookingStep.addEventListener("change", syncKitchenCue);
  kitchenPrevBtn.addEventListener("click", () => goToKitchenStep(selectedCookingIndex() - 1));
  if (cookingVoiceBtn) {
    cookingVoiceBtn.addEventListener("click", toggleCookingVoice);
    updateCookingVoiceUi();
  }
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
      _currentUtterance = null;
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
    cancelCookingVoice();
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
