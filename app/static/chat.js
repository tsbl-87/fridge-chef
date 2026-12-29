(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const authPanel = $("authPanel");
  const authBoot = $("authBoot");
  const chatPanel = $("chatPanel");
  const userBox = $("userBox");
  const userName = $("userName");
  const authForm = $("authForm");
  const authError = $("authError");
  const loginTab = $("loginTab");
  const registerTab = $("registerTab");
  const authSubmit = $("authSubmit");
  const usernameInput = $("username");
  const passwordInput = $("password");
  const chatForm = $("chatForm");
  const messageInput = $("messageInput");
  const sendBtn = $("sendBtn");
  const imageInput = $("imageInput");
  const voiceBtn = $("voiceBtn");
  const voiceWsBtn = $("voiceWsBtn");
  const voiceStatus = $("voiceStatus");
  const stopSpeakBtn = $("stopSpeakBtn");
  const quickPrompts = $("quickPrompts");
  const quickPromptsHeading = $("quickPromptsHeading");
  const morePrompts = document.querySelector(".more-prompts");
  const morePromptsList = $("morePromptsList");
  const defaultMorePromptsHtml = morePromptsList ? morePromptsList.innerHTML : "";
  const recommendationRotator = $("recommendationRotator");
  const recommendationCopy = $("recommendationCopy");
  const recommendationDots = $("recommendationDots");
  const messagesBox = $("messages");
  const newChatBtn = $("newChatBtn");
  const logoutBtn = $("logoutBtn");
  const chatStatus = $("chatStatus");
  const voiceLabel = $("voiceLabel");
  const topbarNewChatBtn = $("topbarNewChatBtn");
  const memoryToggleBtn = $("memoryToggleBtn");
  const conversationHead = $("conversationHead");
  const conversationTitle = $("conversationTitle");
  const sidebarToggleBtn = $("sidebarToggleBtn");
  const sidebarCloseBtn = $("sidebarCloseBtn");
  const sidebarBackdrop = $("sidebarBackdrop");
  const appSidebar = $("appSidebar");
  const conversationNav = $("conversationNav");
  const conversationList = $("conversationList");
  const directionTabs = Array.from(document.querySelectorAll("[data-direction]"));
  const modeStatus = $("modeStatus");
  const DIRECTION_LABELS = { fitness: "健身", healthy: "爱吃", medical: "医疗健康" };
  const DIRECTION_GUIDES = {
    fitness: {
      title: "健身模式已开启",
      text: "告诉我你的目标、今天练什么，或让我把训练和今天的三餐一起安排好。",
    },
    healthy: {
      title: "爱吃模式已开启",
      text: "先问一句「今天吃什么」，或者说说手边有什么食材，我帮你安排下一顿。",
    },
    medical: {
      title: "医疗健康模式已开启",
      text: "这里只提供通用饮食参考，不诊断、不开药、不能替代医生；如有急症请及时就医。",
    },
  };

  let mode = "login";
  let busy = false;
  // 用户已向 AI 提问（含不写聊天记录的语音快问）：让推荐区在提问瞬间隐藏，
  // 不依赖 /api/chat 或 /api/chat/conversations 是否成功。
  let askedSinceNewChat = false;
  let imageBusy = false;
  let voiceTranscript = "";
  let voiceState = "idle";
  let localStream = null;
  let localRecorder = null;
  let localChunks = [];
  let voiceRequestId = 0;
  let wsVoiceState = "idle";
  let wsVoiceStream = null;
  let wsVoiceRecorder = null;
  let wsVoiceChunks = [];
  let wsVoiceRequestId = 0;
  let wsVoiceSocket = null;
  let voiceBackendMode = null;
  let voiceServerEngine = "";
  let browserSpeechSession = null;
  let browserSpeechKind = "";
  let autoSpeak = localStorage.getItem("fridgechef_auto_speak") !== "0";
  let speakingUtterance = null;
  let speakingBubble = null;
  let currentDirection = "healthy";
  let directionSwitching = false;
  let conversations = [];
  let activeConversationId = null;
  let editingConversationId = null;
  let suggestionState = "loading";
  let suggestionSets = { chat: [], plan: [] };
  let suggestionRequestId = 0;
  let suggestionSlowTimer = null;
  let suggestionAbort = null;
  let modeStatusTimer = null;
  let rotatingCopy = [];
  let recommendationBroadcast = "";
  let copyIndex = 0;
  let copyTimer = null;
  const COPY_INTERVAL_MS = 6500;
  const SUGGESTION_SLOW_MS = 8000;
  const BG_JOBS_KEY = "fridgechef_bg_jobs";
  const BG_RETRY_MS = 1200;
  const BG_MAX_WAIT_MS = 10 * 60 * 1000;
  const FALLBACK_HOME_SUGGESTIONS = [
    { id: "fallback-today", label: "今天吃什么", prompt: "今天吃什么？推荐 3 道菜", icon: "bowl" },
    { id: "fallback-nutrition", label: "营养建议", prompt: "帮我看看今天的营养情况", icon: "leaf" },
    { id: "fallback-new-dish", label: "来道新菜", prompt: "给我推荐一道适合我的新菜", icon: "bowl" },
  ];
  const FALLBACK_ROTATING_COPY = [
    "告诉我想吃什么、手边有什么，或者今天的目标，我来帮你收窄选择。",
    "每一餐都算数，不用一次就想得很完美。",
  ];
  const PROMPT_ICONS = {
    bowl: "#icon-bowl",
    leaf: "#icon-leaf",
    bookmark: "#icon-bookmark",
  };

  function errorText(data) {
    if (!data) return "请求失败，请稍后再试。";
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) {
      return data.detail.map((item) => item.msg || String(item)).join("；");
    }
    if (typeof data.message === "string") return data.message;
    return "请求失败，请稍后再试。";
  }

  async function readJson(response) {
    try {
      return await response.json();
    } catch (_error) {
      return {};
    }
  }

  function authHeaders() {
    // 会话在 HttpOnly Cookie 里；auth-session.js 统一补 CSRF 头并处理 401 自动刷新。
    return {};
  }

  function normalizePromptList(raw) {
    if (!Array.isArray(raw)) return [];
    return raw
      .filter((item) => item && typeof item.label === "string" && typeof item.prompt === "string")
      .filter((item) => item.label.trim() && item.prompt.trim())
      .slice(0, 5)
      .map((item, index) => ({
        id: String(item.id || index),
        label: item.label.trim().slice(0, 30),
        prompt: item.prompt.trim().slice(0, 200),
        icon: PROMPT_ICONS[item.icon] ? item.icon : "leaf",
      }));
  }

  function promptStateText(message) {
    const paragraph = document.createElement("p");
    paragraph.className = "prompt-state";
    paragraph.setAttribute("role", "status");
    paragraph.textContent = message;
    return paragraph;
  }

  function appendPromptButtons(container, items) {
    for (const item of items) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "prompt-chip";
      button.dataset.prompt = item.prompt;
      button.textContent = item.label;
      container.appendChild(button);
    }
  }

  function renderMorePrompts() {
    if (!morePromptsList) return;
    const items = suggestionSets.plan || [];
    if (!items.length) return;
    morePromptsList.textContent = "";
    appendPromptButtons(morePromptsList, items);
  }

  function renderQuickPrompts() {
    if (!quickPrompts) return;
    quickPrompts.textContent = "";
    quickPrompts.setAttribute("aria-busy", String(suggestionState === "loading"));
    quickPrompts.dataset.state = suggestionState;
    const items = suggestionSets.chat || [];
    if (items.length) {
      appendPromptButtons(quickPrompts, items);
      if (suggestionState === "loading") {
        const updating = promptStateText("正在更新今天的建议…");
        updating.classList.add("prompt-refreshing");
        quickPrompts.appendChild(updating);
      }
      return;
    }
    if (suggestionState === "loading") {
      const skeletonWrap = document.createElement("span");
      skeletonWrap.className = "prompt-skeletons";
      skeletonWrap.setAttribute("aria-hidden", "true");
      for (let index = 0; index < 3; index += 1) {
        const skeleton = document.createElement("span");
        skeleton.className = "prompt-skeleton";
        skeleton.textContent = "\u00a0";
        skeletonWrap.appendChild(skeleton);
      }
      quickPrompts.appendChild(skeletonWrap);
      const loading = promptStateText("正在准备今天的建议…");
      loading.classList.add("sr-only");
      quickPrompts.appendChild(loading);
      return;
    }
    if (suggestionState === "timeout") {
      appendPromptButtons(quickPrompts, FALLBACK_HOME_SUGGESTIONS);
      quickPrompts.appendChild(promptStateText("建议加载较慢，先展示通用问法。"));
      return;
    }
    if (suggestionState === "error") {
      const wrap = document.createElement("div");
      wrap.className = "prompt-state is-error";
      const message = document.createElement("span");
      message.textContent = "今天的建议没有加载出来。";
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "prompt-retry";
      retry.textContent = "再试一次";
      retry.addEventListener("click", () => void loadHomeSuggestions());
      wrap.append(message, retry);
      quickPrompts.appendChild(wrap);
      return;
    }
    quickPrompts.appendChild(promptStateText("今天暂时没有推荐问法，直接说说你想吃什么也可以。"));
  }

  function renderRotatingCopy() {
    if (!recommendationCopy || !rotatingCopy.length) return;
    recommendationCopy.textContent = rotatingCopy[copyIndex] || "";
    recommendationCopy.classList.remove("is-changing");
    void recommendationCopy.offsetWidth;
    recommendationCopy.classList.add("is-changing");
    if (recommendationDots) {
      recommendationDots.querySelectorAll("button").forEach((dot, index) => {
        dot.setAttribute("aria-pressed", String(index === copyIndex));
      });
    }
  }

  function stopCopyRotation() {
    if (copyTimer !== null) {
      window.clearInterval(copyTimer);
      copyTimer = null;
    }
  }

  function scheduleCopyRotation() {
    stopCopyRotation();
    if (rotatingCopy.length < 2) return;
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    copyTimer = window.setInterval(() => {
      copyIndex = (copyIndex + 1) % rotatingCopy.length;
      renderRotatingCopy();
    }, COPY_INTERVAL_MS);
  }

  function setRotatingCopy(lines) {
    rotatingCopy = Array.from(new Set(
      (Array.isArray(lines) ? lines : [])
        .filter((line) => typeof line === "string" && line.trim())
        .map((line) => line.trim())
    )).slice(0, 4);
    copyIndex = 0;
    stopCopyRotation();
    if (!recommendationRotator || !recommendationCopy || !recommendationDots) return;
    recommendationRotator.hidden = rotatingCopy.length === 0;
    recommendationDots.textContent = "";
    if (!rotatingCopy.length) {
      recommendationCopy.textContent = "";
      return;
    }
    recommendationDots.hidden = rotatingCopy.length < 2;
    rotatingCopy.forEach((_line, index) => {
      const dot = document.createElement("button");
      dot.type = "button";
      dot.className = "recommendation-dot";
      dot.setAttribute("aria-label", "显示第 " + (index + 1) + " 条推荐文案");
      dot.setAttribute("aria-pressed", String(index === copyIndex));
      dot.addEventListener("click", () => {
        copyIndex = index;
        renderRotatingCopy();
      });
      recommendationDots.appendChild(dot);
    });
    renderRotatingCopy();
    scheduleCopyRotation();
  }

  function clearSuggestionSlowTimer() {
    if (suggestionSlowTimer !== null) {
      window.clearTimeout(suggestionSlowTimer);
      suggestionSlowTimer = null;
    }
  }

  function resetHomeSuggestions() {
    suggestionRequestId += 1;
    if (suggestionAbort) {
      suggestionAbort.abort();
      suggestionAbort = null;
    }
    clearSuggestionSlowTimer();
    suggestionState = "loading";
    suggestionSets = { chat: [], plan: [] };
    stopCopyRotation();
    rotatingCopy = [];
    recommendationBroadcast = "";
    copyIndex = 0;
    if (recommendationRotator) recommendationRotator.hidden = true;
    if (recommendationCopy) recommendationCopy.textContent = "";
    if (recommendationDots) recommendationDots.textContent = "";
    if (morePromptsList) morePromptsList.innerHTML = defaultMorePromptsHtml;
    renderQuickPrompts();
  }

  async function loadHomeSuggestions() {
    if (suggestionAbort) suggestionAbort.abort();
    clearSuggestionSlowTimer();
    const requestId = ++suggestionRequestId;
    const controller = new AbortController();
    suggestionAbort = controller;
    // Keep the previous chips/rotator visible while refreshing: switching mode must not
    // turn the recommendation area into an empty loading hole for several seconds.
    suggestionState = "loading";
    renderQuickPrompts();
    suggestionSlowTimer = window.setTimeout(() => {
      suggestionSlowTimer = null;
      if (requestId !== suggestionRequestId || suggestionState !== "loading") return;
      suggestionState = "timeout";
      renderQuickPrompts();
      if (!rotatingCopy.length) setRotatingCopy(FALLBACK_ROTATING_COPY);
    }, SUGGESTION_SLOW_MS);
    try {
      const response = await fetch("/api/chat/suggestions", {
        headers: authHeaders(),
        cache: "no-store",
        signal: controller.signal,
      });
      if (requestId !== suggestionRequestId) return;
      if (response.status === 401) {
        showAuth();
        return;
      }
      if (!response.ok) throw new Error("suggestions request failed");
      const data = await response.json();
      if (requestId !== suggestionRequestId) return;
      suggestionSets = {
        chat: normalizePromptList(data.suggestions),
        plan: normalizePromptList(data.plan_suggestions),
      };
      suggestionState = "ready";
      renderQuickPrompts();
      renderMorePrompts();
      setRotatingCopy(data.rotating_copy);
      recommendationBroadcast = data.ai_generated && typeof data.broadcast === "string"
        ? data.broadcast.trim()
        : "";
      if (recommendationBroadcast) speakReply(recommendationBroadcast, null);
    } catch (_error) {
      if (requestId !== suggestionRequestId) return;
      if (_error && _error.name === "AbortError") return;
      if ((suggestionSets.chat || []).length) {
        // Keep the old chips usable; do not blank them because a refresh failed.
        suggestionState = "ready";
        renderQuickPrompts();
      } else {
        suggestionState = "error";
        rotatingCopy = [];
        if (recommendationRotator) recommendationRotator.hidden = true;
        renderQuickPrompts();
      }
    } finally {
      clearSuggestionSlowTimer();
      if (suggestionAbort === controller) suggestionAbort = null;
    }
  }

  function setMode(nextMode) {
    mode = nextMode;
    const isLogin = mode === "login";
    loginTab.classList.toggle("is-active", isLogin);
    loginTab.setAttribute("aria-pressed", String(isLogin));
    registerTab.classList.toggle("is-active", !isLogin);
    registerTab.setAttribute("aria-pressed", String(!isLogin));
    authSubmit.textContent = isLogin ? "登录" : "注册并进入";
    passwordInput.autocomplete = isLogin ? "current-password" : "new-password";
    authError.textContent = "";
  }

  function showAuth() {
    if (window.fridgechefAuth) window.fridgechefAuth.clear(); // 只清旧版 localStorage 遗留；Cookie 由服务端登出清除
    abortVoiceInput();
    stopSpeaking();
    resetHomeSuggestions();
    setVoiceStatus("");
    conversations = [];
    activeConversationId = null;
    editingConversationId = null;
    renderConversations();
    chatPanel.hidden = true;
    userBox.hidden = true;
    authPanel.hidden = false;
    if (authBoot) authBoot.hidden = true;
    messageInput.value = "";
    document.documentElement.classList.remove("auth-boot-pending");
    document.body.classList.remove("is-authenticated");
    setSidebarOpen(false);
  }

  // 老内核兼容兜底（@supports not (height: 100dvh)）下消息随整页滚动，
  // #messages 没有内部滚动量，内部滚动相关逻辑需改走文档滚动。
  function legacyPageScroll() {
    return document.body.classList.contains("is-authenticated")
      && getComputedStyle(messagesBox).overflowY === "visible"
      && messagesBox.scrollHeight - messagesBox.clientHeight <= 4;
  }

  function scrollMessages() {
    if (legacyPageScroll()) {
      window.scrollTo(0, document.scrollingElement.scrollHeight);
      return;
    }
    messagesBox.scrollTop = messagesBox.scrollHeight;
    syncMessagesTickbar();
  }

  function setVoiceStatus(text) {
    voiceStatus.textContent = text || "";
  }

  function updateVoiceUi() {
    const recording = voiceState === "recording";
    voiceBtn.classList.toggle("is-listening", recording);
    voiceBtn.setAttribute("aria-pressed", String(recording));
    if (voiceLabel) voiceLabel.textContent = recording ? "正在听，松开" : "按住说话";
    voiceBtn.disabled = busy || voiceState === "transcribing" || wsVoiceState !== "idle";
    if (voiceWsBtn) updateVoiceWsUi();
  }

  function supportsLocalVoice() {
    return Boolean(
      navigator.mediaDevices
      && typeof navigator.mediaDevices.getUserMedia === "function"
      && typeof window.MediaRecorder !== "undefined"
      && (window.AudioContext || window.webkitAudioContext)
    );
  }

  function browserSpeechFallbackAvailable() {
    return Boolean(
      window.FridgeChefBrowserSpeech
      && window.FridgeChefBrowserSpeech.isSupported()
    );
  }

  async function detectVoiceBackend() {
    if (voiceBackendMode) return voiceBackendMode;
    try {
      const response = await fetch("/api/voice/status", { headers: authHeaders() });
      if (response.ok) {
        const data = await readJson(response);
        voiceBackendMode = data.server_available ? "server" : "browser";
        voiceServerEngine = typeof data.engine === "string" ? data.engine : "";
        return voiceBackendMode;
      }
    } catch (_error) {
      // 状态探测失败时按浏览器能力兜底；状态码 401 会在实际回答请求时处理。
    }
    return "browser";
  }

  function startBrowserSpeechSession(kind, handlers) {
    if (browserSpeechSession) {
      browserSpeechSession.abort();
      browserSpeechSession = null;
    }
    browserSpeechKind = kind;
    const finish = () => {
      if (browserSpeechKind !== kind) return;
      browserSpeechSession = null;
      browserSpeechKind = "";
    };
    let session;
    try {
      session = window.FridgeChefBrowserSpeech.start({
        lang: "zh-CN",
        onInterim: handlers.onInterim,
        onResult: (text) => {
          finish();
          handlers.onResult(text);
        },
        onError: (error) => {
          finish();
          handlers.onError(error);
        },
        onEnd: finish,
      });
    } catch (_error) {
      browserSpeechSession = null;
      browserSpeechKind = "";
      throw _error;
    }
    browserSpeechSession = session;
    return session;
  }

  function stopBrowserSpeechSession(kind) {
    if (browserSpeechKind !== kind || !browserSpeechSession) return false;
    browserSpeechSession.stop();
    return true;
  }

  function abortBrowserSpeechSession(kind) {
    if (browserSpeechKind !== kind || !browserSpeechSession) return false;
    const session = browserSpeechSession;
    browserSpeechSession = null;
    browserSpeechKind = "";
    session.abort();
    return true;
  }

  function stopLocalStream(stream) {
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

  async function encodeBlobToWav(blob) {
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

  async function handleRecordingStop(requestId, mimeType) {
    const captured = localChunks.slice();
    localChunks = [];
    if (localStream) {
      stopLocalStream(localStream);
      localStream = null;
    }
    localRecorder = null;
    if (requestId !== voiceRequestId) return;
    if (!captured.length) {
      voiceState = "idle";
      updateVoiceUi();
      setVoiceStatus("没有听清，请再试一次或直接用文字输入。");
      return;
    }
    try {
      const wav = await encodeBlobToWav(new Blob(captured, { type: mimeType || "audio/webm" }));
      if (requestId !== voiceRequestId) return;
      const response = await fetch("/api/voice/transcribe", {
        method: "POST",
        headers: { ...authHeaders(), "Content-Type": "audio/wav" },
        body: wav,
      });
      if (requestId !== voiceRequestId) return;
      if (response.status === 401) {
        voiceState = "idle";
        updateVoiceUi();
        showAuth();
        authError.textContent = "登录已过期，请重新登录。";
        return;
      }
      if (!response.ok) {
        const data = await readJson(response);
        throw new Error(errorText(data) || "语音识别失败，请重试或用文字输入。");
      }
      const data = await readJson(response);
      if (requestId !== voiceRequestId) return;
      const text = (data.text || "").trim();
      voiceState = "idle";
      updateVoiceUi();
      if (text) {
        voiceTranscript = text;
        messageInput.value = voiceTranscript;
        setVoiceStatus("已转成文字，确认后点发送。");
        messageInput.focus();
      } else {
        setVoiceStatus("没有听清，请再试一次或直接用文字输入。");
      }
    } catch (error) {
      if (requestId !== voiceRequestId) return;
      voiceState = "idle";
      updateVoiceUi();
      const detail = error && typeof error.message === "string" ? error.message : "";
      setVoiceStatus(/[\u4e00-\u9fff]/.test(detail) ? detail : "语音识别失败，请重试或用文字输入。");
    }
  }

  async function startVoiceInput() {
    if (voiceState !== "idle" || wsVoiceState !== "idle") return;
    if (busy) {
      setVoiceStatus("小胜还在回复，请稍等一下再语音输入。");
      return;
    }
    voiceTranscript = "";
    stopSpeaking();
    voiceState = "starting";
    const requestId = ++voiceRequestId;
    updateVoiceUi();
    setVoiceStatus("正在准备语音识别…");
    const backend = await detectVoiceBackend();
    if (requestId !== voiceRequestId) return;
    if (backend === "browser") {
      if (!browserSpeechFallbackAvailable()) {
        voiceState = "idle";
        updateVoiceUi();
        setVoiceStatus("当前浏览器不支持在线语音识别，请用最新版 Chrome / Edge，或直接用文字输入。");
        return;
      }
      try {
        startBrowserSpeechSession("input", {
          onInterim: (finalText, interim) => {
            if (requestId !== voiceRequestId) return;
            const heard = String(interim || finalText || "").trim();
            if (heard) setVoiceStatus("正在听…" + heard);
          },
          onResult: (text) => {
            if (requestId !== voiceRequestId) return;
            voiceState = "idle";
            updateVoiceUi();
            const clean = String(text || "").trim();
            if (!clean) {
              setVoiceStatus("没有听清，请再试一次或直接用文字输入。");
              return;
            }
            voiceTranscript = clean;
            messageInput.value = voiceTranscript;
            setVoiceStatus("已转成文字（浏览器语音识别），确认后点发送。");
            messageInput.focus();
          },
          onError: (error) => {
            if (requestId !== voiceRequestId) return;
            voiceState = "idle";
            updateVoiceUi();
            setVoiceStatus((error && error.message) || "浏览器语音识别失败，请用文字输入。");
          },
        });
      } catch (_error) {
        voiceState = "idle";
        updateVoiceUi();
        setVoiceStatus("浏览器语音识别启动失败，请用文字输入。");
        return;
      }
      voiceState = "recording";
      updateVoiceUi();
      setVoiceStatus("正在听（浏览器语音识别，需联网），松开按钮结束。");
      return;
    }
    if (!supportsLocalVoice()) {
      voiceState = "idle";
      updateVoiceUi();
      setVoiceStatus("麦克风不可用，请用文字输入");
      return;
    }
    setVoiceStatus("正在打开麦克风…");
    let stream;
    try {
      stream = await window.FridgeChefAudioInput.openMicrophone();
    } catch (_error) {
      if (requestId !== voiceRequestId) return;
      voiceState = "idle";
      updateVoiceUi();
      setVoiceStatus("麦克风不可用，请用文字输入");
      return;
    }
    if (requestId !== voiceRequestId) {
      stopLocalStream(stream);
      return;
    }
    localStream = stream;
    localChunks = [];
    let recorder;
    try {
      recorder = new MediaRecorder(stream);
    } catch (_error) {
      stopLocalStream(stream);
      localStream = null;
      voiceState = "idle";
      updateVoiceUi();
      setVoiceStatus("麦克风不可用，请用文字输入");
      return;
    }
    localRecorder = recorder;
    recorder.ondataavailable = (event) => {
      if (event.data && event.data.size) localChunks.push(event.data);
    };
    recorder.onstop = () => {
      handleRecordingStop(requestId, recorder.mimeType);
    };
    try {
      recorder.start();
    } catch (_error) {
      localRecorder = null;
      stopLocalStream(stream);
      localStream = null;
      voiceState = "idle";
      updateVoiceUi();
      setVoiceStatus("麦克风不可用，请用文字输入");
      return;
    }
    voiceState = "recording";
    updateVoiceUi();
    setVoiceStatus("正在听，松开按钮结束。");
  }

  function stopVoiceInput() {
    if (voiceState === "starting") {
      voiceRequestId += 1;
      abortBrowserSpeechSession("input");
      voiceState = "idle";
      updateVoiceUi();
      setVoiceStatus("");
      return;
    }
    if (voiceState !== "recording") return;
    voiceState = "transcribing";
    updateVoiceUi();
    setVoiceStatus("正在转成文字…");
    if (stopBrowserSpeechSession("input")) return;
    if (!localRecorder) {
      voiceState = "idle";
      updateVoiceUi();
      setVoiceStatus("语音识别失败，请重试或用文字输入。");
      return;
    }
    try {
      localRecorder.stop();
    } catch (_error) {
      localRecorder = null;
      if (localStream) {
        stopLocalStream(localStream);
        localStream = null;
      }
      voiceState = "idle";
      updateVoiceUi();
      setVoiceStatus("语音识别失败，请重试或用文字输入。");
    }
  }

  function abortVoiceInput() {
    voiceRequestId += 1;
    abortBrowserSpeechSession("input");
    if (localRecorder) {
      localRecorder.onstop = null;
      try {
        if (localRecorder.state !== "inactive") localRecorder.stop();
      } catch (_error) {
        // 录音已经停止时不需要再处理。
      }
      localRecorder = null;
    }
    if (localStream) {
      stopLocalStream(localStream);
      localStream = null;
    }
    localChunks = [];
    voiceState = "idle";
    updateVoiceUi();
  }

  function updateVoiceWsUi() {
    if (!voiceWsBtn) return;
    const listening = wsVoiceState === "recording";
    voiceBtn.disabled = busy || voiceState === "transcribing" || wsVoiceState !== "idle";
    voiceWsBtn.classList.toggle("is-listening", listening);
    voiceWsBtn.setAttribute("aria-pressed", String(listening));
    voiceWsBtn.disabled = (
      busy
      || voiceState !== "idle"
      || wsVoiceState === "starting"
      || wsVoiceState === "transcribing"
    );
    if (listening) voiceWsBtn.textContent = "正在听，松开";
    else if (wsVoiceState === "starting") voiceWsBtn.textContent = "打开麦克风…";
    else if (wsVoiceState === "transcribing") voiceWsBtn.textContent = "正在回答…";
    else voiceWsBtn.textContent = "语音快问";
  }

  function abortVoiceWsInput() {
    wsVoiceRequestId += 1;
    abortBrowserSpeechSession("quick");
    if (wsVoiceSocket) {
      wsVoiceSocket.onopen = null;
      wsVoiceSocket.onmessage = null;
      wsVoiceSocket.onerror = null;
      wsVoiceSocket.onclose = null;
      try {
        wsVoiceSocket.close();
      } catch (_error) {
        // 连接已经关闭时不需要再处理。
      }
      wsVoiceSocket = null;
    }
    if (wsVoiceRecorder) {
      wsVoiceRecorder.onstop = null;
      try {
        if (wsVoiceRecorder.state !== "inactive") wsVoiceRecorder.stop();
      } catch (_error) {
        // 录音已经停止时不需要再处理。
      }
      wsVoiceRecorder = null;
    }
    if (wsVoiceStream) {
      stopLocalStream(wsVoiceStream);
      wsVoiceStream = null;
    }
    wsVoiceChunks = [];
    wsVoiceState = "idle";
    updateVoiceWsUi();
  }

  function stopVoiceWsInput() {
    if (wsVoiceState === "starting") {
      abortVoiceWsInput();
      setVoiceStatus("");
      return;
    }
    if (wsVoiceState !== "recording") return;
    wsVoiceState = "transcribing";
    updateVoiceWsUi();
    setVoiceStatus("正在识别并查答案…");
    if (stopBrowserSpeechSession("quick")) return;
    if (!wsVoiceRecorder) {
      wsVoiceState = "idle";
      updateVoiceWsUi();
      setVoiceStatus("语音快问失败，请用文字输入。");
      return;
    }
    try {
      wsVoiceRecorder.stop();
    } catch (_error) {
      abortVoiceWsInput();
      setVoiceStatus("语音快问失败，请用文字输入。");
    }
  }

  function blobToBase64(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const result = String(reader.result || "");
        resolve(result.indexOf(",") >= 0 ? result.slice(result.indexOf(",") + 1) : result);
      };
      reader.onerror = () => reject(new Error("audio read failed"));
      reader.readAsDataURL(blob);
    });
  }

  function askVoiceSocketOnce(payload) {
    return new Promise((resolve, reject) => {
      const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
      const socket = new WebSocket(scheme + "//" + window.location.host + "/ws/voice");
      wsVoiceSocket = socket;
      let finished = false;
      let transcript = "";
      const closeSocket = () => {
        socket.onopen = null;
        socket.onmessage = null;
        socket.onerror = null;
        socket.onclose = null;
        try {
          socket.close();
        } catch (_error) {
          // 连接已经断开。
        }
        if (wsVoiceSocket === socket) wsVoiceSocket = null;
      };
      const fail = (message, code) => {
        if (finished) return;
        finished = true;
        closeSocket();
        const error = new Error(message || "语音快问失败");
        error.code = code || "";
        reject(error);
      };
      socket.onopen = () => {
        socket.send(JSON.stringify(payload));
      };
      socket.onmessage = (event) => {
        let message;
        try {
          message = JSON.parse(String(event.data || ""));
        } catch (_error) {
          return;
        }
        if (message.type === "transcript") {
          transcript = String(message.text || "");
          setVoiceStatus("听到了：" + transcript + "，正在查答案…");
          return;
        }
        if (message.type === "reply") {
          if (finished) return;
          finished = true;
          closeSocket();
          resolve({ ...message, transcript });
          return;
        }
        if (message.type === "error") {
          fail(message.message, message.code);
        }
      };
      socket.onerror = () => fail("语音快问连接失败，请用文字输入。");
      socket.onclose = (event) => {
        if (finished) return;
        fail(
          event.code === 4401 ? "登录已过期，请重新登录。" : "语音快问连接中断，请用文字输入。",
          event.code === 4401 ? "unauthorized" : "",
        );
      };
    });
  }

  async function askVoiceWithRefresh(payload) {
    try {
      return await askVoiceSocketOnce(payload);
    } catch (error) {
      if (error && error.code === "unauthorized" && window.fridgechefAuth) {
        const refreshed = await window.fridgechefAuth.refresh();
        if (refreshed) return await askVoiceSocketOnce(payload);
      }
      throw error;
    }
  }

  function askVoiceWs(audioBase64) {
    return askVoiceWithRefresh({
      type: "audio", audio_base64: audioBase64, mime_type: "audio/wav",
    });
  }

  async function askVoiceAnswerHttp(text) {
    const response = await fetch("/api/voice/ask", {
      method: "POST",
      headers: { ...authHeaders(), "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    if (response.status === 401) {
      const error = new Error("登录已过期，请重新登录。");
      error.code = "unauthorized";
      throw error;
    }
    const data = await readJson(response);
    if (!response.ok) throw new Error(errorText(data) || "语音快问失败，请用文字输入。");
    return { transcript: data.transcript || text, ...data };
  }

  async function askVoiceAudioHttp(wav) {
    const response = await fetch("/api/voice/ask-audio", {
      method: "POST",
      headers: { ...authHeaders(), "Content-Type": "audio/wav" },
      body: wav,
    });
    if (response.status === 401) {
      const error = new Error("登录已过期，请重新登录。");
      error.code = "unauthorized";
      throw error;
    }
    const data = await readJson(response);
    if (!response.ok) throw new Error(errorText(data) || "语音快问失败，请用文字输入。");
    return data;
  }

  function finishVoiceWsReply(reply, requestId) {
    if (requestId !== wsVoiceRequestId) return;
    wsVoiceState = "idle";
    updateVoiceWsUi();
    addMessage("user", reply.transcript || "语音提问");
    const bubble = addMessage("assistant", reply.answer || "菜谱库里暂时没有找到相关做法。");
    speakReply(reply.speak_text || reply.answer || "", bubble);
    setVoiceStatus("已回答（语音快问不写入聊天记录）。");
  }

  async function answerBrowserVoiceText(text, requestId) {
    if (requestId !== wsVoiceRequestId) return;
    const clean = String(text || "").trim();
    if (!clean) {
      wsVoiceState = "idle";
      updateVoiceWsUi();
      setVoiceStatus("没有听清，请再试一次或直接用文字输入。");
      return;
    }
    wsVoiceState = "transcribing";
    updateVoiceWsUi();
    setVoiceStatus("听到了：" + clean + "，正在查答案…");
    try {
      const reply = await askVoiceAnswerHttp(clean);
      finishVoiceWsReply(reply, requestId);
    } catch (error) {
      if (requestId !== wsVoiceRequestId) return;
      wsVoiceState = "idle";
      updateVoiceWsUi();
      if (error && error.code === "unauthorized") {
        showAuth();
        authError.textContent = "登录已过期，请重新登录。";
        return;
      }
      setVoiceStatus((error && error.message) || "语音快问失败，请用文字输入。");
    }
  }

  async function handleVoiceWsStop(requestId, mimeType) {
    const captured = wsVoiceChunks.slice();
    wsVoiceChunks = [];
    if (wsVoiceStream) {
      stopLocalStream(wsVoiceStream);
      wsVoiceStream = null;
    }
    wsVoiceRecorder = null;
    if (requestId !== wsVoiceRequestId) return;
    if (!captured.length) {
      wsVoiceState = "idle";
      updateVoiceWsUi();
      setVoiceStatus("没有听清，请再试一次或直接用文字输入。");
      return;
    }
    try {
      const wav = await encodeBlobToWav(new Blob(captured, { type: mimeType || "audio/webm" }));
      if (requestId !== wsVoiceRequestId) return;
      let reply;
      if (voiceServerEngine === "windows-speech-offline") {
        try {
          const audioBase64 = await blobToBase64(wav);
          if (requestId !== wsVoiceRequestId) return;
          reply = await askVoiceWs(audioBase64);
        } catch (_error) {
          if (requestId !== wsVoiceRequestId) return;
          reply = await askVoiceAudioHttp(wav);
        }
      } else {
        reply = await askVoiceAudioHttp(wav);
      }
      finishVoiceWsReply(reply, requestId);
    } catch (error) {
      if (requestId !== wsVoiceRequestId) return;
      wsVoiceState = "idle";
      updateVoiceWsUi();
      if (error && error.code === "unauthorized") {
        showAuth();
        authError.textContent = "登录已过期，请重新登录。";
        return;
      }
      setVoiceStatus((error && error.message) || "语音快问失败，请用文字输入。");
    }
  }

  async function startVoiceWsInput() {
    if (wsVoiceState !== "idle" || voiceState !== "idle") return;
    if (busy) {
      setVoiceStatus("小胜还在回复，请稍等一下再语音输入。");
      return;
    }
    if (typeof WebSocket === "undefined") {
      setVoiceStatus("当前浏览器不支持语音快问，请用文字输入");
      return;
    }
    askedSinceNewChat = true;
    syncConversationChrome();
    stopSpeaking();
    wsVoiceState = "starting";
    const requestId = ++wsVoiceRequestId;
    updateVoiceWsUi();
    setVoiceStatus("正在准备语音识别…");
    const backend = await detectVoiceBackend();
    if (requestId !== wsVoiceRequestId) return;
    if (backend === "browser") {
      if (!browserSpeechFallbackAvailable()) {
        wsVoiceState = "idle";
        updateVoiceWsUi();
        setVoiceStatus("当前浏览器不支持在线语音识别，请用最新版 Chrome / Edge，或直接用文字输入。");
        return;
      }
      try {
        startBrowserSpeechSession("quick", {
          onInterim: (finalText, interim) => {
            if (requestId !== wsVoiceRequestId) return;
            const heard = String(interim || finalText || "").trim();
            if (heard) setVoiceStatus("正在听…" + heard);
          },
          onResult: (text) => {
            void answerBrowserVoiceText(text, requestId);
          },
          onError: (error) => {
            if (requestId !== wsVoiceRequestId) return;
            wsVoiceState = "idle";
            updateVoiceWsUi();
            setVoiceStatus((error && error.message) || "浏览器语音识别失败，请用文字输入。");
          },
        });
      } catch (_error) {
        wsVoiceState = "idle";
        updateVoiceWsUi();
        setVoiceStatus("浏览器语音识别启动失败，请用文字输入。");
        return;
      }
      wsVoiceState = "recording";
      updateVoiceWsUi();
      setVoiceStatus("正在听（浏览器语音识别，需联网），松开后直接回答。");
      return;
    }
    if (!supportsLocalVoice()) {
      wsVoiceState = "idle";
      updateVoiceWsUi();
      setVoiceStatus("麦克风不可用，请用文字输入");
      return;
    }
    setVoiceStatus("正在打开麦克风…");
    let stream;
    try {
      stream = await window.FridgeChefAudioInput.openMicrophone();
    } catch (_error) {
      if (requestId !== wsVoiceRequestId) return;
      wsVoiceState = "idle";
      updateVoiceWsUi();
      setVoiceStatus("麦克风不可用，请用文字输入");
      return;
    }
    if (requestId !== wsVoiceRequestId) {
      stopLocalStream(stream);
      return;
    }
    wsVoiceStream = stream;
    wsVoiceChunks = [];
    let recorder;
    try {
      recorder = new MediaRecorder(stream);
    } catch (_error) {
      stopLocalStream(stream);
      wsVoiceStream = null;
      wsVoiceState = "idle";
      updateVoiceWsUi();
      setVoiceStatus("麦克风不可用，请用文字输入");
      return;
    }
    wsVoiceRecorder = recorder;
    recorder.ondataavailable = (event) => {
      if (event.data && event.data.size) wsVoiceChunks.push(event.data);
    };
    recorder.onstop = () => {
      void handleVoiceWsStop(requestId, recorder.mimeType);
    };
    try {
      recorder.start();
    } catch (_error) {
      wsVoiceRecorder = null;
      stopLocalStream(stream);
      wsVoiceStream = null;
      wsVoiceState = "idle";
      updateVoiceWsUi();
      setVoiceStatus("麦克风不可用，请用文字输入");
      return;
    }
    wsVoiceState = "recording";
    updateVoiceWsUi();
    setVoiceStatus("正在听，松开按钮后直接回答。");
  }

  function supportsSynthesis() {
    return Boolean(window.speechSynthesis) && typeof window.SpeechSynthesisUtterance === "function";
  }

  function clearSpeechUi() {
    if (speakingBubble) {
      speakingBubble.classList.remove("is-speaking");
      speakingBubble = null;
    }
    speakingUtterance = null;
    stopSpeakBtn.hidden = true;
  }

  function stopSpeaking() {
    if (supportsSynthesis()) {
      try {
        window.speechSynthesis.cancel();
      } catch (_error) {
        // 浏览器已经结束时 cancel 可能抛错，忽略。
      }
    }
    clearSpeechUi();
  }

  function getTtsVolume() {
    const raw = localStorage.getItem("fridgechef_tts_volume");
    if (raw === null || raw === "") return 1;
    const stored = Number(raw);
    if (!Number.isFinite(stored)) return 1;
    return Math.min(1, Math.max(0, stored / 100));
  }

  function speakReply(text, bubble, force = false) {
    const spokenText = plainAssistantText(text);
    if ((!autoSpeak && !force) || !spokenText || !supportsSynthesis()) return;
    stopSpeaking();
    const utterance = new window.SpeechSynthesisUtterance(spokenText);
    utterance.lang = "zh-CN";
    utterance.rate = 1.05;
    utterance.pitch = 1;
    utterance.volume = getTtsVolume();
    if (window.fridgechefVoice) window.fridgechefVoice.apply(utterance);
    speakingUtterance = utterance;
    speakingBubble = bubble || null;
    if (speakingBubble) speakingBubble.classList.add("is-speaking");
    stopSpeakBtn.hidden = false;
    utterance.onend = () => {
      if (speakingUtterance !== utterance) return;
      clearSpeechUi();
    };
    utterance.onerror = (event) => {
      if (speakingUtterance !== utterance) return;
      if (event.error === "interrupted" || event.error === "canceled") return;
      clearSpeechUi();
    };
    try {
      window.speechSynthesis.speak(utterance);
    } catch (_error) {
      clearSpeechUi();
    }
  }

  function removeEmptyNotes() {
    messagesBox.querySelectorAll(".empty-note").forEach((el) => el.remove());
  }

  function clearMessages() {
    messagesBox.querySelectorAll(".message-row").forEach((el) => el.remove());
    removeEmptyNotes();
    askedSinceNewChat = false;
    syncConversationChrome();
  }

  function conversationTitleFromText(raw) {
    const compact = (raw || "").trim().replace(/\s+/g, " ");
    if (!compact) return "";
    // A bare number like "123" is not a useful conversation title; use the mode label instead.
    if (/^[\d\s\p{P}\p{S}]+$/u.test(compact)) return "";
    if (compact.length < 2) return "";
    return compact.length > 18 ? compact.slice(0, 18) + "…" : compact;
  }

  function findConversation(id) {
    return conversations.find((item) => Number(item.id) === Number(id)) || null;
  }

  function renderConversations() {
    if (!conversationList || !conversationNav) return;
    conversationNav.hidden = conversations.length === 0;
    conversationList.replaceChildren();
    for (const conversation of conversations) {
      const isActive = Number(conversation.id) === Number(activeConversationId);
      const row = document.createElement("div");
      row.className = "conversation-row" + (isActive ? " is-active" : "");
      row.dataset.conversationId = String(conversation.id);
      row.setAttribute("role", "listitem");
      if (Number(conversation.id) === Number(editingConversationId)) {
        const input = document.createElement("input");
        input.type = "text";
        input.className = "conversation-rename-input";
        input.maxLength = 40;
        input.value = conversation.title || "";
        input.setAttribute("aria-label", "重命名对话");
        let cancelled = false;
        input.addEventListener("click", (event) => event.stopPropagation());
        input.addEventListener("keydown", (event) => {
          if (event.isComposing) return;
          if (event.key === "Enter") {
            event.preventDefault();
            input.blur();
          } else if (event.key === "Escape") {
            event.preventDefault();
            cancelled = true;
            editingConversationId = null;
            renderConversations();
            const button = conversationList.querySelector(
              '[data-conversation-id="' + String(conversation.id) + '"] .conversation-rename',
            );
            if (button) button.focus();
          }
        });
        input.addEventListener("blur", () => {
          if (cancelled) return;
          void finishRenameConversation(conversation.id, input.value);
        });
        row.appendChild(input);
      } else {
        const open = document.createElement("button");
        open.type = "button";
        open.className = "conversation-open";
        open.title = conversation.title || "新对话";
        open.setAttribute("aria-label", "打开对话：" + (conversation.title || "新对话"));
        if (isActive) open.setAttribute("aria-current", "true");
        const title = document.createElement("span");
        title.className = "conversation-title";
        title.textContent = conversation.title || "新对话";
        open.appendChild(title);
        open.addEventListener("click", () => void selectConversation(conversation.id));
        row.appendChild(open);

        const rename = document.createElement("button");
        rename.type = "button";
        rename.className = "conversation-rename";
        rename.title = "重命名";
        rename.setAttribute("aria-label", "重命名对话：" + (conversation.title || "新对话"));
        rename.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#icon-edit"></use></svg>';
        rename.addEventListener("click", (event) => {
          event.stopPropagation();
          beginRenameConversation(conversation.id);
        });
        row.appendChild(rename);
      }
      conversationList.appendChild(row);
    }
  }

  function beginRenameConversation(id) {
    if (busy || editingConversationId !== null || !findConversation(id)) return;
    editingConversationId = Number(id);
    renderConversations();
    const input = conversationList && conversationList.querySelector(".conversation-rename-input");
    if (input) {
      input.focus();
      input.select();
    }
  }

  async function finishRenameConversation(id, value) {
    const conversation = findConversation(id);
    editingConversationId = null;
    if (!conversation) {
      renderConversations();
      return;
    }
    const previousTitle = conversation.title;
    const nextTitle = String(value || "").trim().slice(0, 40);
    if (!nextTitle || nextTitle === previousTitle) {
      renderConversations();
      return;
    }
    try {
      const response = await fetch("/api/chat/conversations/" + encodeURIComponent(String(id)), {
        method: "PATCH",
        headers: { ...authHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({ title: nextTitle }),
      });
      if (response.status === 401) {
        showAuth();
        chatStatus.textContent = "登录已过期，请重新登录。";
        return;
      }
      const data = await readJson(response);
      if (!response.ok) throw new Error(errorText(data));
      const index = conversations.findIndex((item) => Number(item.id) === Number(id));
      if (index >= 0) conversations[index] = { ...conversations[index], ...data };
      chatStatus.textContent = "对话已重命名。";
    } catch (error) {
      const holder = findConversation(id);
      if (holder) holder.title = previousTitle;
      chatStatus.textContent = (error && error.message) || "重命名失败，请稍后再试。";
    } finally {
      renderConversations();
      syncConversationChrome();
    }
  }

  async function loadConversations({ selectLatest = false } = {}) {
    try {
      const response = await fetch("/api/chat/conversations", {
        headers: authHeaders(),
        cache: "no-store",
      });
      if (response.status === 401) {
        showAuth();
        chatStatus.textContent = "登录已过期，请重新登录。";
        return [];
      }
      if (!response.ok) return conversations;
      const rows = await response.json();
      conversations = Array.isArray(rows) ? rows : [];
    } catch (_error) {
      return conversations;
    }
    if (selectLatest && !activeConversationId && conversations.length > 0) {
      activeConversationId = Number(conversations[0].id);
    }
    if (activeConversationId && !findConversation(activeConversationId)) activeConversationId = null;
    renderConversations();
    syncConversationChrome();
    return conversations;
  }

  async function selectConversation(id) {
    if (busy || editingConversationId !== null) return;
    const conversation = findConversation(id);
    if (!conversation) return;
    if (Number(activeConversationId) === Number(id)) {
      if (document.body.classList.contains("sidebar-open")) setSidebarOpen(false);
      return;
    }
    stopSpeaking();
    activeConversationId = Number(id);
    clearMessages();
    renderConversations();
    syncConversationChrome();
    await loadHistory(activeConversationId);
    if (document.body.classList.contains("sidebar-open")) setSidebarOpen(false);
    messageInput.focus();
  }

  async function ensureConversationForMessage() {
    if (activeConversationId) return activeConversationId;
    const response = await fetch("/api/chat/conversations", {
      method: "POST",
      headers: authHeaders(),
    });
    if (response.status === 401) {
      showAuth();
      throw new Error("登录已过期，请重新登录。");
    }
    const data = await readJson(response);
    if (!response.ok) throw new Error(errorText(data));
    activeConversationId = Number(data.id);
    conversations = [data, ...conversations.filter((item) => Number(item.id) !== Number(data.id))];
    editingConversationId = null;
    renderConversations();
    syncConversationChrome();
    return activeConversationId;
  }

  function applyConversationMeta(id, title) {
    if (!id) return;
    activeConversationId = Number(id);
    let conversation = findConversation(id);
    if (!conversation) {
      conversation = { id: Number(id), title: title || "新对话", title_is_auto: true };
      conversations.unshift(conversation);
    } else if (title) {
      conversation.title = title;
    }
    renderConversations();
    syncConversationChrome();
  }

  function syncConversationChrome() {
    const hasMessages = Boolean(messagesBox.querySelector(".message-row"));
    const chatting = hasMessages || askedSinceNewChat;
    chatPanel.classList.toggle("is-chatting", chatting);
    syncEmptyComposerLayout();
    // 提问后直接置 hidden，不再只靠 .is-chatting 的 CSS 规则（避免旧缓存/时序残留）。
    for (const element of [quickPromptsHeading, quickPrompts, morePrompts]) {
      if (element) element.hidden = chatting;
    }
    if (!hasMessages) messagesBox.hidden = true;
    if (conversationHead) conversationHead.hidden = !hasMessages;
    if (!conversationTitle) return;
    const firstUser = messagesBox.querySelector(".message-row.is-user .message-bubble p");
    const raw = (firstUser && firstUser.textContent ? firstUser.textContent : "").trim();
    const activeConversation = findConversation(activeConversationId);
    const activeTitle = activeConversation && activeConversation.title && activeConversation.title !== "新对话"
      ? activeConversation.title
      : "";
    const title = activeTitle || conversationTitleFromText(raw);
    conversationTitle.textContent = hasMessages
      ? (title || (DIRECTION_LABELS[currentDirection] || "爱吃") + "模式对话")
      : "新的对话";
  }

  // 空态输入区：空间足够时居中，空间不足时保留贴底布局，避免输入框遮住推荐问法。
  function syncEmptyComposerLayout() {
    if (!chatPanel) return;
    const active = !chatPanel.classList.contains("is-chatting")
      && !chatPanel.hidden
      && document.body.classList.contains("is-authenticated");
    if (!active) {
      chatPanel.classList.remove("is-empty-centered");
      chatPanel.style.removeProperty("--empty-composer-pad");
      return;
    }
    const chatBottom = chatPanel.querySelector(".chat-bottom");
    const composer = chatPanel.querySelector(".composer");
    if (!chatBottom || !composer) return;
    const panelRect = chatPanel.getBoundingClientRect();
    const bottomRect = chatBottom.getBoundingClientRect();
    const composerRect = composer.getBoundingClientRect();
    if (!bottomRect.height || !composerRect.height) {
      chatPanel.classList.remove("is-empty-centered");
      chatPanel.style.removeProperty("--empty-composer-pad");
      return;
    }
    let topBottom = 0;
    for (const element of [chatPanel.querySelector(".chat-intro"), quickPromptsHeading, quickPrompts, morePrompts]) {
      if (!element) continue;
      const rect = element.getBoundingClientRect();
      if (rect.height > 0) topBottom = Math.max(topBottom, rect.bottom);
    }
    const topEnd = topBottom - panelRect.top;
    const blockHeight = bottomRect.height;
    const composerOffset = composerRect.top + composerRect.height / 2 - bottomRect.top;
    const pad = Math.ceil(
      chatPanel.clientHeight + topEnd - window.innerHeight
      + 2 * panelRect.top + 2 * composerOffset - blockHeight
    );
    const free = chatPanel.clientHeight - topEnd - blockHeight - pad;
    if (pad < 0 || free < 24) {
      chatPanel.classList.remove("is-empty-centered");
      chatPanel.style.removeProperty("--empty-composer-pad");
      return;
    }
    chatPanel.style.setProperty("--empty-composer-pad", pad + "px");
    chatPanel.classList.add("is-empty-centered");
  }

  function showEmptyNote(title, text) {
    removeEmptyNotes();
    const note = document.createElement("div");
    note.className = "empty-note";
    const titleLine = document.createElement("p");
    titleLine.className = "empty-title";
    titleLine.textContent = title;
    const textLine = document.createElement("p");
    textLine.textContent = text;
    note.appendChild(titleLine);
    note.appendChild(textLine);
    messagesBox.appendChild(note);
    messagesBox.hidden = false;
    syncEmptyComposerLayout();
  }

  function attachFeedbackControls(bubble, messageId) {
    if (!messageId || bubble.querySelector(".message-feedback")) return;
    const wrap = document.createElement("div");
    wrap.className = "message-feedback";
    wrap.setAttribute("role", "group");
    wrap.setAttribute("aria-label", "这条回答有帮助吗");

    const label = document.createElement("span");
    label.className = "message-feedback-label";
    label.textContent = "这条回答有帮助吗？";

    const up = document.createElement("button");
    up.type = "button";
    up.className = "feedback-button";
    up.textContent = "有帮助";
    const down = document.createElement("button");
    down.type = "button";
    down.className = "feedback-button";
    down.textContent = "没帮助";
    const status = document.createElement("span");
    status.className = "feedback-status";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");

    async function submit(helpful, reason) {
      if (wrap.dataset.submitted === "1") return;
      up.disabled = true;
      down.disabled = true;
      status.textContent = "正在记录反馈…";
      try {
        const response = await fetch("/api/feedback", {
          method: "POST",
          headers: { ...authHeaders(), "Content-Type": "application/json" },
          body: JSON.stringify({
            helpful,
            message_id: messageId,
            ...(reason ? { reason: String(reason).slice(0, 120) } : {}),
          }),
        });
        if (!response.ok) throw new Error("feedback failed");
        wrap.dataset.submitted = "1";
        up.setAttribute("aria-pressed", String(helpful));
        down.setAttribute("aria-pressed", String(!helpful));
        status.textContent = helpful
          ? "谢谢反馈。"
          : "已记下，会用于改进回答。";
      } catch (_error) {
        up.disabled = false;
        down.disabled = false;
        status.textContent = "反馈没记上，请稍后再试。";
      }
    }

    up.addEventListener("click", () => { void submit(true); });
    const reasonRow = document.createElement("span");
    reasonRow.className = "feedback-reasons";
    reasonRow.hidden = true;
    reasonRow.setAttribute("role", "group");
    reasonRow.setAttribute("aria-label", "没帮助的原因（可选）");
    for (const reason of ["事实不准", "不合口味", "太长", "听不懂", "其他"]) {
      const reasonButton = document.createElement("button");
      reasonButton.type = "button";
      reasonButton.className = "feedback-button feedback-reason";
      reasonButton.textContent = reason;
      reasonButton.addEventListener("click", () => {
        reasonRow.hidden = true;
        void submit(false, reason);
      });
      reasonRow.appendChild(reasonButton);
    }
    const skipReason = document.createElement("button");
    skipReason.type = "button";
    skipReason.className = "feedback-button feedback-reason";
    skipReason.textContent = "跳过原因";
    skipReason.addEventListener("click", () => {
      reasonRow.hidden = true;
      void submit(false, "");
    });
    reasonRow.appendChild(skipReason);
    down.addEventListener("click", () => {
      if (wrap.dataset.submitted === "1") return;
      reasonRow.hidden = false;
      status.textContent = "可选一个原因，也可以跳过。";
    });

    const replay = document.createElement("button");
    replay.type = "button";
    replay.className = "feedback-button";
    replay.textContent = "朗读";
    replay.addEventListener("click", () => {
      const text = bubble.querySelector("p");
      if (!supportsSynthesis()) {
        status.textContent = "当前浏览器不支持语音朗读。";
        return;
      }
      speakReply(text ? text.textContent : "", bubble, true);
    });

    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "feedback-button";
    copy.textContent = "复制";
    copy.addEventListener("click", async () => {
      const text = bubble.querySelector("p");
      const plain = text ? text.textContent : "";
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(plain);
        } else {
          const fallback = document.createElement("textarea");
          fallback.value = plain;
          fallback.setAttribute("readonly", "");
          fallback.style.position = "fixed";
          fallback.style.opacity = "0";
          document.body.appendChild(fallback);
          fallback.select();
          const copied = document.execCommand("copy");
          fallback.remove();
          if (!copied) throw new Error("copy failed");
        }
        status.textContent = "已复制。";
      } catch (_error) {
        status.textContent = "复制失败，请手动选择文字。";
      }
    });

    wrap.append(copy, replay, label, up, down, status, reasonRow);
    bubble.appendChild(wrap);
  }

  const TOOL_LABELS = {
    recommend_recipes: "推荐菜谱",
    get_recipe: "读取菜谱",
    generate_recipe: "生成菜谱",
    save_custom_recipe: "保存我的菜谱",
    list_my_recipes: "查看我的菜谱",
    add_shopping_items: "加入购物清单",
    create_reminder: "设置提醒",
    get_fitness_profile: "读取健身档案",
    set_fitness_scene: "记录健身场景",
    log_meal: "记录一餐",
    log_weight: "记录体重",
    set_fitness_goals: "设置健身目标",
    set_health_mode: "切换饮食模式",
    get_health_report: "查看健康记录",
    lookup_nutrition: "查询营养数据",
    web_lookup: "联网查询",
    get_fitness_advice: "查看健身建议",
    health_rules: "查看健康规则",
    manage_memory: "更新长期记忆",
  };
  const TERM_LABELS = {
    gain_muscle: "增肌", gain_weight: "增重", lose_fat: "减脂", lose_weight: "减肥",
    body_recomp: "塑形", maintain: "维持", fitness_goals: "健身目标", profile_direction: "饮食方向",
    fitness: "健身", healthy: "爱吃", medical: "医疗健康",
    ...TOOL_LABELS,
  };

  function plainAssistantText(text) {
    let out = window.FridgeChefAssistantText.markdownToPlain(text);
    out = window.FridgeChefAssistantText.stripServingMentions(out);
    out = out.replace(/冰箱管家|冰箱助手/g, "小胜");
    out = out.replace(/\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b/g, (word) => TERM_LABELS[word] || "");
    out = out.replace(/\b(gain_muscle|gain_weight|lose_fat|lose_weight|body_recomp|maintain|fitness_goals|profile_direction|fitness|healthy|medical)\b/gi, (word) => TERM_LABELS[word.toLowerCase()] || word);
    out = out.replace(/[（(]\s*[)）]/g, "").replace(/[ \t]+([，。；：])/g, "$1");
    return out;
  }

  function addMessage(role, text, messageId) {
    removeEmptyNotes();
    messagesBox.hidden = false;
    const row = document.createElement("div");
    row.className = "message-row " + (role === "user" ? "is-user" : "is-assistant");

    const roleLabel = document.createElement("div");
    roleLabel.className = "message-role";
    roleLabel.textContent = role === "user" ? "你" : "小胜";

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    const content = document.createElement("p");
    content.textContent = role === "assistant" ? plainAssistantText(text) : text;
    bubble.appendChild(content);

    if (role === "assistant" && messageId) attachFeedbackControls(bubble, messageId);

    row.appendChild(roleLabel);
    row.appendChild(bubble);
    messagesBox.appendChild(row);
    syncConversationChrome();
    scrollMessages();
    return bubble;
  }

  function renderRecipeActions(bubble, items) {
    const previous = bubble.querySelector(".message-recipe-actions");
    if (previous) previous.remove();
    if (!Array.isArray(items) || !items.length) return;
    const wrap = document.createElement("div");
    wrap.className = "message-recipe-actions";
    wrap.setAttribute("role", "group");
    wrap.setAttribute("aria-label", "查看推荐菜做法");
    const seen = new Set();
    for (const item of items) {
      if (!item || typeof item !== "object") continue;
      const recipe = item.recipe && typeof item.recipe === "object" ? item.recipe : item;
      const rawId = recipe.id ?? recipe.recipe_id ?? item.recipe_id;
      const recipeId = Number(rawId);
      const title = String(recipe.title || item.title || "").trim();
      if (!Number.isInteger(recipeId) || recipeId <= 0 || seen.has(recipeId) || !title) continue;
      seen.add(recipeId);
      const link = document.createElement("a");
      link.className = "message-recipe-action";
      link.href = "/ui/recipe/" + encodeURIComponent(String(recipeId));
      link.textContent = "看做法 · " + title;
      link.setAttribute("aria-label", "查看「" + title + "」的做法");
      wrap.appendChild(link);
      if (seen.size >= 8) break;
    }
    if (!wrap.childElementCount) return;
    const paragraph = bubble.querySelector("p");
    if (paragraph && paragraph.parentNode === bubble) paragraph.after(wrap);
    else bubble.appendChild(wrap);
  }

  function setBusy(value) {
    busy = value;
    sendBtn.disabled = value;
    voiceBtn.disabled = value;
    messageInput.disabled = value;
    newChatBtn.disabled = value;
    if (topbarNewChatBtn) topbarNewChatBtn.disabled = value;
    if (value) {
      stopVoiceInput();
      abortVoiceWsInput();
    }
    chatStatus.textContent = value ? "正在回复，请稍等。" : "回复完成。";
    updateVoiceUi();
  }

  function addToolChip(bubble, name, summary, args) {
    const chip = document.createElement("span");
    chip.className = "tool-chip";
    const label = TOOL_LABELS[name] || "系统操作";
    chip.textContent = summary && summary !== "已完成" ? label + "：" + summary : label + "：已完成";
    chip.title = "系统已执行的操作";
    bubble.insertBefore(chip, bubble.firstChild);
    scrollMessages();
  }

  function renderMealPlanCard(bubble, plan, focusCard) {
    const api = window.FridgeChefMealPlanCard;
    if (!api || typeof api.render !== "function") return;
    const old = bubble.querySelector(".meal-plan-card");
    if (old) old.remove();
    let card = null;
    try {
      card = api.render(plan, {
        onAction: function (prompt) {
          if (busy) return;
          if (prompt && typeof sendMessage === "function") sendMessage(prompt);
        },
      });
    } catch (_error) {
      card = null;
    }
    if (!card) return;
    const feedback = bubble.querySelector(".message-feedback");
    if (feedback) bubble.insertBefore(card, feedback);
    else bubble.appendChild(card);
    scrollMessages();
    if (focusCard) {
      window.setTimeout(function () {
        try {
          card.scrollIntoView({ block: "start" });
        } catch (_error) {
          card.scrollIntoView();
        }
      }, 30);
    }
  }

  async function loadHistory(conversationId = activeConversationId) {
    if (!conversationId) return;
    const response = await fetch(
      "/api/chat/history?limit=50&conversation_id=" + encodeURIComponent(String(conversationId)),
      {
      headers: authHeaders(),
      },
    );
    if (response.status === 401) {
      showAuth();
      authError.textContent = "登录已过期，请重新登录。";
      return;
    }
    if (response.status === 404) {
      activeConversationId = null;
      renderConversations();
      syncConversationChrome();
      return;
    }
    if (!response.ok) return;
    const rows = await response.json();
    if (!Array.isArray(rows) || rows.length === 0) return;
    removeEmptyNotes();
    for (const row of rows) {
      if (row.role === "user" || row.role === "assistant") {
        const bubble = addMessage(row.role, row.content || "", row.id);
        if (row.role === "assistant") {
          if (row.meal_plan) renderMealPlanCard(bubble, row.meal_plan);
          if (row.recommendations) renderRecipeActions(bubble, row.recommendations);
        }
      }
    }
    // 最后一条只有用户消息、没有助手回复：说明上一次生成被切页/刷新/断网打断，
    // 后端只在回复完整时入库，历史里就留下"孤儿"消息，页面看起来像一片空白。
    const last = rows[rows.length - 1];
    if (last && last.role === "user") {
      showEmptyNote(
        "上一条回复没有完成",
        "可能是切换页面或网络中断打断了生成。直接再问一次就行，不用等。",
      );
    }
    void resumePendingJobs();
  }

  function setMemoryToggle(enabled) {
    if (!memoryToggleBtn) return;
    memoryToggleBtn.setAttribute("aria-pressed", String(enabled));
    memoryToggleBtn.textContent = enabled ? "记忆：开" : "记忆：关";
    memoryToggleBtn.title = enabled
      ? "长期记忆已开启：会自动记住并参考你的长期偏好"
      : "长期记忆已关闭：不自动写入、不引用已有记忆";
  }

  async function loadMemoryToggle() {
    if (!memoryToggleBtn) return;
    try {
      const response = await fetch("/api/memory", { headers: authHeaders() });
      if (!response.ok) return;
      const data = await response.json();
      setMemoryToggle(data.enabled !== false);
    } catch (_error) {
      // 读不到时保留按钮当前状态，不阻止聊天。
    }
  }

  async function toggleMemoryFromChat() {
    if (!memoryToggleBtn) return;
    const next = memoryToggleBtn.getAttribute("aria-pressed") !== "true";
    memoryToggleBtn.disabled = true;
    try {
      const response = await fetch("/api/memory/settings", {
        method: "PATCH",
        headers: { ...authHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: next }),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) throw new Error("memory toggle failed");
      const enabled = Boolean(data.enabled);
      setMemoryToggle(enabled);
      chatStatus.textContent = enabled
        ? "长期记忆已开启：后续聊天会自动记住并参考你的长期偏好。"
        : "长期记忆已关闭：不再自动写入或引用记忆，已有条目仍保留。";
    } catch (_error) {
      chatStatus.textContent = "记忆开关没有保存成功，请稍后再试。";
    } finally {
      memoryToggleBtn.disabled = false;
    }
  }

  async function showChat(username) {
    authPanel.hidden = true;
    if (authBoot) authBoot.hidden = true;
    chatPanel.hidden = false;
    userBox.hidden = false;
    document.documentElement.classList.remove("auth-boot-pending");
    document.body.classList.add("is-authenticated");
    userName.textContent = username || "";
    setVoiceStatus("");
    updateVoiceUi();
    clearMessages();
    conversations = [];
    activeConversationId = null;
    editingConversationId = null;
    renderConversations();
    // Initial home has no transcript/empty-note block; the hero, mode tabs and suggestion
    // chips are the start state. Mode guides/new-chat notes are shown later explicitly.
    messagesBox.hidden = true;
    void loadHomeSuggestions();
    void loadDirection();
    void loadMemoryToggle();
    const requestedConversationId = requestedConversationFromUrl();
    await loadConversations({ selectLatest: true });
    // 其它页面侧栏的对话名称带 ?conversation=<id>，进聊天页时直接打开那一条。
    if (requestedConversationId && findConversation(requestedConversationId)) {
      activeConversationId = requestedConversationId;
      renderConversations();
      syncConversationChrome();
    }
    if (activeConversationId) await loadHistory(activeConversationId);
    if (!messageInput.value.trim()) applyPromptFromUrl();
    messageInput.focus();
  }

  function requestedConversationFromUrl() {
    const url = new URL(window.location.href);
    const raw = url.searchParams.get("conversation");
    const id = Number(raw);
    if (!raw || !Number.isInteger(id) || id <= 0) return null;
    url.searchParams.delete("conversation");
    window.history.replaceState(null, "", url.pathname + url.search + url.hash);
    return id;
  }

  function applyPromptFromUrl() {
    const url = new URL(window.location.href);
    const prompt = (url.searchParams.get("prompt") || "").slice(0, 2000);
    if (!prompt) return;
    messageInput.value = prompt;
    url.searchParams.delete("prompt");
    window.history.replaceState(null, "", url.pathname + url.search + url.hash);
  }

  async function handleAuthSubmit(event) {
    event.preventDefault();
    authError.textContent = "";
    const username = usernameInput.value.trim();
    const password = passwordInput.value;
    if (!username) {
      authError.textContent = "先填用户名。";
      usernameInput.focus();
      return;
    }
    if (password.length < 8) {
      authError.textContent = "密码至少 8 位。";
      passwordInput.focus();
      return;
    }
    authSubmit.disabled = true;
    try {
      const response = await fetch("/api/auth/" + mode, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      const data = await readJson(response);
      if (!response.ok) {
        authError.textContent = errorText(data);
        return;
      }
      // 登录响应已 Set-Cookie（HttpOnly access + refresh）；不在 JS 里保存任何 token。
      if (window.fridgechefAuth) window.fridgechefAuth.clear();
      usernameInput.value = "";
      passwordInput.value = "";
      await showChat((data.user && data.user.username) || username);
    } catch (_error) {
      authError.textContent = "网络开小差了，请稍后再试。";
    } finally {
      authSubmit.disabled = false;
    }
  }

  function readBgJobs() {
    try {
      const raw = JSON.parse(localStorage.getItem(BG_JOBS_KEY) || "[]");
      return Array.isArray(raw) ? raw.filter((item) => item && item.jobId) : [];
    } catch (_error) {
      return [];
    }
  }

  function writeBgJobs(entries) {
    try {
      localStorage.setItem(BG_JOBS_KEY, JSON.stringify(entries));
    } catch (_error) {
      // 隐私模式下 localStorage 可能不可写，后台任务本身不受影响。
    }
  }

  function rememberBgJob(jobId, conversationId) {
    const rest = readBgJobs().filter((item) => item.jobId !== jobId);
    rest.push({ jobId, conversationId: Number(conversationId) || 0, cursor: 0 });
    writeBgJobs(rest.slice(-20));
  }

  function setBgJobCursor(jobId, cursor) {
    const entries = readBgJobs();
    const entry = entries.find((item) => item.jobId === jobId);
    if (!entry) return;
    entry.cursor = Number(cursor) || 0;
    writeBgJobs(entries);
  }

  function forgetBgJob(jobId) {
    writeBgJobs(readBgJobs().filter((item) => item.jobId !== jobId));
  }

  async function handleSse(response, bubble, onProgress) {
    if (!response.body) throw new Error("浏览器不支持流式读取");
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let finalText = "";
    let seen = Number(bubble.dataset.eventsSeen || "0");
    const consume = (block) => {
      finalText = handleSseBlock(block, bubble, finalText);
      // 只统计带 data: 的事件块（心跳注释不算），与后端事件日志游标对齐。
      if (block.includes("data:")) {
        seen += 1;
        bubble.dataset.eventsSeen = String(seen);
        if (onProgress) onProgress(seen);
      }
    };
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() || "";
      for (const block of blocks) consume(block);
    }
    if (buffer.trim()) consume(buffer);
    return finalText;
  }

  // 正在思考图标：直接提问与后台恢复都立刻挂上；思考清单建立后由标题里的圆环接管。
  function setThinkingIndicator(bubble, label) {
    let node = bubble.querySelector(".thinking-indicator");
    if (!label) {
      if (node) node.remove();
      return;
    }
    if (!node) {
      node = document.createElement("div");
      node.className = "thinking-indicator";
      const ring = document.createElement("span");
      ring.className = "thinking-indicator-ring";
      ring.setAttribute("aria-hidden", "true");
      const text = document.createElement("span");
      text.className = "thinking-indicator-text";
      node.appendChild(ring);
      node.appendChild(text);
      bubble.insertBefore(node, bubble.querySelector("p"));
    }
    node.querySelector(".thinking-indicator-text").textContent = label;
    node.dataset.label = label;
  }

  function setThinkingStatus(bubble, text) {
    const status = bubble.querySelector(".message-thinking .thinking-status");
    if (status) status.textContent = text;
  }

  function ensureThinkingBlock(bubble) {
    let box = bubble.querySelector(".message-thinking");
    if (!box) {
      box = document.createElement("details");
      box.className = "message-thinking";
      box.open = true;
      const summary = document.createElement("summary");
      const ring = document.createElement("span");
      ring.className = "thinking-indicator-ring";
      ring.setAttribute("aria-hidden", "true");
      summary.appendChild(ring);
      const status = document.createElement("span");
      status.className = "thinking-status";
      status.textContent = "思考中…";
      const duration = document.createElement("span");
      duration.className = "thinking-duration";
      duration.textContent = "· 已思考 0.0s";
      summary.appendChild(status);
      summary.appendChild(duration);
      const wrap = document.createElement("div");
      wrap.className = "thinking-steps-wrap";
      const steps = document.createElement("div");
      steps.className = "thinking-steps";
      wrap.appendChild(steps);
      box.appendChild(summary);
      box.appendChild(wrap);
      // 刻度式滚动条挂在消息区真正的滚动条上，思考区只负责文字清单。
      bubble.insertBefore(box, bubble.querySelector("p"));
      setThinkingIndicator(bubble, null); // 标题圆环接管，避免两个图标同时出现
      startThinkingClock(bubble);
    }
    return box;
  }

  const THINKING_TICK = 14; // 刻度间距，与 CSS 的 repeating-linear-gradient 一致
  const THINKING_STEP_INTERVAL = 90; // 思考步骤逐条渐显间隔，避免一次性全部铺开
  const TICKBAR_HEIGHT_RATIO = 0.5; // 刻度轨道占消息区高度的一半，垂直居中

  // 耗时既是过程指标也是最终结论：思考中实时跳秒，完成后定格。
  function formatThinkingDuration(seconds) {
    if (seconds < 1) return "<1s";
    if (seconds < 60) return seconds.toFixed(1) + "s";
    return Math.floor(seconds / 60) + "m " + Math.floor(seconds % 60) + "s";
  }

  function startThinkingClock(bubble) {
    if (bubble._thinkingClock) return;
    const node = bubble.querySelector(".thinking-duration");
    if (!node) return;
    const tick = () => {
      const startedAt = Number(bubble.dataset.startedAt || 0);
      if (!startedAt) return;
      node.textContent = "· 已思考 "
        + formatThinkingDuration(Math.max(0, (Date.now() - startedAt) / 1000));
    };
    tick();
    bubble._thinkingClock = setInterval(tick, 100);
  }

  function stopThinkingClock(bubble) {
    if (!bubble._thinkingClock) return;
    clearInterval(bubble._thinkingClock);
    bubble._thinkingClock = null;
  }

  // 一列灰色短横随清单实际高度铺开（不设固定长度），黑色游标标出当前进度。
  // 图4：消息区右侧的刻度轨道（刻度 + 黑色游标 + 灰色滑块），贴着消息区可视区域定位。
  function syncMessagesTickbar() {
    const bar = $("messagesTickbar");
    const cursor = $("messagesTickCursor");
    const thumb = $("messagesTickThumb");
    if (!bar || !cursor || !thumb || !messagesBox || !chatPanel) return;
    if (legacyPageScroll()) { bar.hidden = true; return; }
    const active = document.body.classList.contains("is-authenticated")
      && chatPanel.classList.contains("is-chatting")
      && !messagesBox.hidden && !chatPanel.hidden;
    bar.hidden = !active;
    if (!active) return;
    const rect = messagesBox.getBoundingClientRect();
    const host = chatPanel.getBoundingClientRect();
    const fullHeight = messagesBox.clientHeight;
    // 刻度轨道只占消息区高度的一半并垂直居中，避免整屏刻度看起来太长。
    const height = Math.max(THINKING_TICK * 2, Math.round(fullHeight * TICKBAR_HEIGHT_RATIO));
    bar.style.top = (rect.top - host.top + Math.round((fullHeight - height) / 2)) + "px";
    bar.style.left = (rect.right - host.left - 31) + "px";
    bar.style.height = height + "px";
    const overflow = messagesBox.scrollHeight - messagesBox.clientHeight;
    const ratio = overflow > 4
      ? Math.min(1, Math.max(0, messagesBox.scrollTop / overflow))
      : 1;
    const ticks = Math.max(2, Math.floor(height / THINKING_TICK));
    cursor.style.top = Math.round(ratio * (ticks - 1)) * THINKING_TICK + "px";
    const thumbHeight = Math.max(24, Math.round(height * (fullHeight / Math.max(1, messagesBox.scrollHeight))));
    thumb.style.height = thumbHeight + "px";
    thumb.style.top = Math.round(ratio * (height - thumbHeight)) + "px";
  }

  // 把模型思考原文拆成一句一条的短步骤，形态贴近「已完成」清单，而不是一整段长文。
  // 用捕获组切分以保留句末标点；换行单独成段，避免多个增量拼接时吞字。
  function splitThinking(text) {
    const parts = String(text || "").split(/([。！？!?]+|\n+)/);
    const out = [];
    let carry = "";
    for (const part of parts) {
      if (!part) continue;
      if (/^\n+$/.test(part)) {
        if (carry.trim()) out.push(carry.trim());
        carry = "";
        continue;
      }
      carry += part;
      if (/[。！？!?]$/.test(part)) {
        if (carry.trim()) out.push(carry.trim());
        carry = "";
      }
    }
    if (carry.trim()) out.push(carry.trim());
    return out;
  }

  // 收到的思考/工具步骤先入队，按固定间隔一条一条显示，不一次性全部铺开。
  function thinkingQueue(bubble) {
    if (!bubble._thinkingQueue) bubble._thinkingQueue = [];
    return bubble._thinkingQueue;
  }

  function drainOneThinkingStep(bubble) {
    const queue = thinkingQueue(bubble);
    const item = queue.shift();
    if (!item) return;
    let text = item.text;
    if (item.kind === "thought") {
      // 增量边界恰好落在标点上时，把标点归位到上一条，保证拼接后与原文一致。
      const lead = text.match(/^[。！？!?]+/);
      if (lead) {
        const pending = [...queue].reverse().find((q) => q.kind === "thought");
        if (pending) {
          pending.text += lead[0];
        } else {
          const steps = bubble.querySelector(".thinking-steps");
          const previous = steps && [...steps.querySelectorAll(".thinking-step.is-thought")].pop();
          if (previous) previous.textContent += lead[0];
        }
        text = text.slice(lead[0].length);
      }
    }
    if (text) appendThinkingStep(bubble, text, item.kind);
  }

  function scheduleThinkingDrain(bubble, immediate = false) {
    if (bubble._thinkingTimer || !thinkingQueue(bubble).length) return;
    // 先挂上 timer 再入队：同一批 SSE 事件里的多条步骤只排队，不会逐条被"立即显示"。
    bubble._thinkingTimer = setTimeout(() => {
      bubble._thinkingTimer = null;
      drainOneThinkingStep(bubble);
      scheduleThinkingDrain(bubble);
      scrollMessages();
    }, immediate ? 0 : THINKING_STEP_INTERVAL);
  }

  function enqueueThinkingStep(bubble, text, kind) {
    thinkingQueue(bubble).push({ text, kind });
    scheduleThinkingDrain(bubble, true);
  }

  function flushThinkingQueue(bubble) {
    if (bubble._thinkingTimer) {
      clearTimeout(bubble._thinkingTimer);
      bubble._thinkingTimer = null;
    }
    while (thinkingQueue(bubble).length) drainOneThinkingStep(bubble);
  }

  function appendThoughtSteps(bubble, content) {
    const box = ensureThinkingBlock(bubble);
    for (const sentence of splitThinking(content)) {
      enqueueThinkingStep(bubble, sentence, "thought");
    }
    return box;
  }

  function appendThinkingStep(bubble, text, kind) {
    const box = ensureThinkingBlock(bubble);
    const steps = box.querySelector(".thinking-steps");
    const step = document.createElement("div");
    step.className = "thinking-step is-" + kind;
    step.textContent = text;
    steps.appendChild(step);
    steps.scrollTop = steps.scrollHeight;
    syncMessagesTickbar();
    return box;
  }

  function finishThinking(bubble, statusText) {
    setThinkingIndicator(bubble, null);
    const box = bubble.querySelector(".message-thinking");
    if (!box) return;
    // 还有步骤在排队时，等它们逐条出完再标记「已完成」。
    if (thinkingQueue(bubble).length || bubble._thinkingTimer) {
      setTimeout(() => finishThinking(bubble, statusText), THINKING_STEP_INTERVAL);
      return;
    }
    stopThinkingClock(bubble);
    box.classList.add("is-done");
    const status = box.querySelector(".thinking-status");
    if (status) status.textContent = statusText;
    const startedAt = Number(bubble.dataset.startedAt || 0);
    if (startedAt) {
      const seconds = Math.max(0, (Date.now() - startedAt) / 1000);
      const node = box.querySelector(".thinking-duration");
      if (node) node.textContent = "· 思考了 " + formatThinkingDuration(seconds);
    }
    syncMessagesTickbar();
  }

  function handleSseBlock(block, bubble, finalText) {
    const dataLine = block.split("\n").find((line) => line.startsWith("data:"));
    if (!dataLine) return finalText;
    const raw = dataLine.slice(5).trim();
    if (!raw) return finalText;
    if (raw === "[DONE]") {
      bubble.dataset.jobStreamDone = "1";
      return finalText;
    }
    let data;
    try {
      data = JSON.parse(raw);
    } catch (_error) {
      return finalText;
    }
    const contentParagraph = bubble.querySelector("p");
    if (data.type === "delta") {
      const raw = (bubble.dataset.rawAnswer || "") + (data.content || "");
      bubble.dataset.rawAnswer = raw;
      contentParagraph.textContent = plainAssistantText(raw);
      scrollMessages();
    } else if (data.type === "reasoning" || data.type === "tool_call") {
      // 思考过程与工具步骤不再展示，只显示最终回答。
    } else if (data.type === "error") {
      const errorLine = document.createElement("div");
      errorLine.className = "message-error";
      errorLine.textContent = data.message || "模型暂时不可用。";
      bubble.appendChild(errorLine);
    } else if (data.type === "final") {
      finalText = data.content || finalText;
      if (finalText) {
        bubble.dataset.rawAnswer = finalText;
        contentParagraph.textContent = plainAssistantText(finalText);
      }
      if (data.message_id) attachFeedbackControls(bubble, data.message_id);
      if (data.conversation_id) {
        applyConversationMeta(data.conversation_id, data.conversation_title);
      }
      if (data.recommendations) renderRecipeActions(bubble, data.recommendations);
      if (data.meal_plan) renderMealPlanCard(bubble, data.meal_plan, true);
    }
    scrollMessages();
    return finalText;
  }

  function finishBackground(bubble, jobId) {
    forgetBgJob(jobId);
    delete bubble.dataset.background;
    chatStatus.textContent = "";
    const text = bubble.querySelector("p").textContent.trim();
    if (text) speakReply(text, bubble);
    void loadConversations();
  }

  // 连接断开后按游标续订后台任务；任务本身在服务端独立运行，不受页面影响。
  async function resumeJob(jobId, bubble) {
    const deadline = Date.now() + BG_MAX_WAIT_MS;
    bubble.dataset.background = "1";
    chatStatus.textContent = "这条回复正在后台生成，切页或刷新也不会中断，完成后会自动出现。";
    while (Date.now() < deadline) {
      if (bubble.dataset.jobStreamDone === "1") {
        finishBackground(bubble, jobId);
        return;
      }
      const cursor = Number(bubble.dataset.eventsSeen || "0");
      try {
        const response = await fetch(
          "/api/chat/jobs/" + encodeURIComponent(jobId) + "/stream?from=" + cursor,
          { headers: authHeaders(), cache: "no-store" },
        );
        if (response.status === 404) {
          forgetBgJob(jobId);
          chatStatus.textContent = "";
          void loadHistory(activeConversationId);
          return;
        }
        if (response.status === 401) {
          showAuth();
          return;
        }
        if (!response.ok) throw new Error("job stream failed");
        await handleSse(response, bubble, (seen) => setBgJobCursor(jobId, seen));
        if (bubble.dataset.jobStreamDone === "1") {
          finishBackground(bubble, jobId);
          return;
        }
      } catch (_error) {
        // 再断也没关系，下一轮继续续订。
      }
      await new Promise((resolve) => setTimeout(resolve, BG_RETRY_MS));
    }
    chatStatus.textContent = "后台生成时间较长，稍后刷新页面即可看到完整回复。";
  }

  // 页面刷新/重新进入时找回仍在运行的后台任务（不依赖 localStorage 里存的 job id）。
  async function resumePendingJobs() {
    if (messagesBox.querySelector('.message-bubble[data-background="1"]')) return;
    let response;
    try {
      response = await fetch("/api/chat/jobs", { headers: authHeaders(), cache: "no-store" });
    } catch (_error) {
      return;
    }
    if (response.status === 401) return;
    if (!response.ok) return;
    const jobs = await response.json().catch(() => null);
    if (!Array.isArray(jobs)) return;
    const saved = readBgJobs();
    const savedIds = new Set(saved.map((item) => item.jobId));
    for (const job of jobs) {
      if (job.status !== "running") {
        if (savedIds.has(job.job_id)) forgetBgJob(job.job_id);
        continue;
      }
      if (Number(activeConversationId) !== Number(job.conversation_id)) continue;
      removeEmptyNotes(); // 覆盖「上一条回复没有完成」，它其实还在后台跑
      const rows = messagesBox.querySelectorAll(".message-row.is-assistant .message-bubble");
      const lastBubble = rows.length ? rows[rows.length - 1] : null;
      const reusable = lastBubble
        && !lastBubble.querySelector("p").textContent.trim()
        && !lastBubble.dataset.jobStreamDone;
      const bubble = reusable ? lastBubble : addMessage("assistant", "");
      // 后台任务自带服务端创建时间，刷新回来后耗时仍然从提问那一刻算起。
      bubble.dataset.startedAt = Number(job.created_at)
        ? String(Number(job.created_at) * 1000)
        : (bubble.dataset.startedAt || String(Date.now()));
      bubble.dataset.jobId = job.job_id;
      bubble.dataset.eventsSeen = "0"; // 新气泡从头回放，保证正文完整
      rememberBgJob(job.job_id, job.conversation_id);
      void resumeJob(job.job_id, bubble);
      return;
    }
    for (const entry of saved) {
      if (!jobs.some((job) => job.job_id === entry.jobId)) forgetBgJob(entry.jobId);
    }
  }

  async function sendMessage(text) {
    if (busy) return;
    const message = text.trim();
    if (!message) {
      messageInput.focus();
      return;
    }
    askedSinceNewChat = true;
    syncConversationChrome();
    stopSpeaking();
    setBusy(true);
    if (!activeConversationId) {
      try {
        await ensureConversationForMessage();
      } catch (error) {
        setBusy(false);
        chatStatus.textContent = (error && error.message) || "新对话创建失败，请稍后重试。";
        messageInput.focus();
        return;
      }
    }
    const conversationId = activeConversationId;
    addMessage("user", message);
    messageInput.value = "";
    setVoiceStatus("");
    const bubble = addMessage("assistant", "");
    bubble.dataset.startedAt = String(Date.now());
    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { ...authHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({ message, conversation_id: conversationId }),
      });
      if (response.status === 401) {
        showAuth();
        authError.textContent = "登录已过期，请重新登录。";
        return;
      }
      if (!response.ok) {
        const data = await readJson(response);
        throw new Error(errorText(data));
      }
      const jobId = response.headers.get("X-Chat-Job-Id");
      if (jobId) {
        bubble.dataset.jobId = jobId;
        rememberBgJob(jobId, conversationId);
      }
      await handleSse(response, bubble, jobId ? (seen) => setBgJobCursor(jobId, seen) : null);
      const answerNode = bubble.querySelector("p");
      if (bubble.dataset.jobStreamDone === "1" && !answerNode.textContent.trim()) {
        answerNode.textContent = "我暂时没有组织好回答，换个说法再试试。";
      }
      if (jobId) {
        if (bubble.dataset.jobStreamDone === "1") finishBackground(bubble, jobId);
        else void resumeJob(jobId, bubble); // SSE 断了，后台任务仍在生成
      } else {
        const replyText = answerNode.textContent.trim();
        if (replyText) speakReply(replyText, bubble);
      }
    } catch (error) {
      const jobId = bubble.dataset.jobId;
      if (jobId) {
        void resumeJob(jobId, bubble);
      } else {
        const errorLine = document.createElement("div");
        errorLine.className = "message-error";
        errorLine.textContent = error.message || "网络开小差了，请稍后再试。";
        bubble.appendChild(errorLine);
        void resumePendingJobs();
      }
    } finally {
      setBusy(false);
      messageInput.focus();
      void loadDirection();
      await loadConversations();
    }
  }

  function imageAnswerText(data) {
    const lines = [data.message || "识别完成。"];
    if (data.favorite_note) lines.push(data.favorite_note);
    for (const [index, item] of (data.recommendations || []).entries()) {
      const badge = item.badge ? "【" + item.badge + "】" : "";
      const proteinBadge = item.protein_badge ? "【" + item.protein_badge + "】" : "";
      let line = `${index + 1}. ${badge}${proteinBadge}${item.title}：${item.calories_kcal} kcal，蛋白质 ${item.protein_g} g`;
      if (item.reason) line += "。" + item.reason;
      lines.push(line);
    }
    if (data.disclaimer) lines.push(data.disclaimer);
    return lines.join("\n");
  }

  function readImageAsDataUrl(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("image read failed"));
      reader.readAsDataURL(file);
    });
  }

  async function processImageFile(file) {
    if (!["image/jpeg", "image/jpg", "image/png", "image/webp"].includes(file.type)) {
      addMessage("assistant", "只支持 JPG、PNG 或 WebP 图片。");
      return true;
    }
    if (file.size > 8 * 1024 * 1024) {
      addMessage("assistant", "图片不能超过 8 MB。");
      return true;
    }
    const userBubble = addMessage("user", "选择了一张图片");
    const bubble = addMessage("assistant", "正在看这张图片…");
    const paragraph = bubble.querySelector("p");
    chatStatus.textContent = "正在看这张图片，请稍等一下。";
    let streamedText = "";
    try {
      const dataUrl = await readImageAsDataUrl(file);
      const preview = document.createElement("img");
      preview.className = "message-image";
      preview.src = dataUrl;
      preview.alt = "选择的图片：" + file.name;
      const previewTarget = userBubble.querySelector("p");
      if (previewTarget) userBubble.insertBefore(preview, previewTarget);
      else userBubble.appendChild(preview);
      const response = await fetch("/api/recipes/recognize/stream", {
        method: "POST",
        headers: { ...authHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({ image_base64: dataUrl, mime_type: file.type, limit: 5 }),
      });
      if (response.status === 401) {
        showAuth();
        return false;
      }
      if (!response.ok) {
        const data = await readJson(response);
        paragraph.textContent = errorText(data);
        return;
      }
      if (!response.body || typeof response.body.getReader !== "function") {
        throw new Error("当前浏览器不支持流式图片回答，请换用最新版 Chrome 或 Edge。");
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let finalData = null;
      let streamError = "";
      const handleEvent = (event) => {
        if (!event || typeof event !== "object") return;
        if (event.type === "delta" && typeof event.text === "string") {
          streamedText += event.text;
          paragraph.textContent = streamedText;
          scrollMessages();
        } else if (event.type === "final" && event.data && typeof event.data === "object") {
          finalData = event.data;
        } else if (event.type === "error") {
          streamError = event.message || "图片识别失败，请稍后再试。";
        }
      };
      const consumeBlocks = () => {
        let boundary = buffer.indexOf("\n\n");
        while (boundary >= 0) {
          const block = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          const dataLines = block
            .split("\n")
            .filter((line) => line.startsWith("data:"))
            .map((line) => line.slice(5).trimStart());
          if (dataLines.length) {
            try {
              handleEvent(JSON.parse(dataLines.join("\n")));
            } catch (_error) {
              // 非 JSON 的心跳或局部片段忽略，等下一块完整事件。
            }
          }
          boundary = buffer.indexOf("\n\n");
        }
      };
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
        consumeBlocks();
      }
      buffer += decoder.decode().replace(/\r\n/g, "\n");
      if (buffer.trim()) {
        buffer += "\n\n";
        consumeBlocks();
      }
      if (streamError) throw new Error(streamError);
      if (!streamedText && finalData && typeof finalData.message === "string") {
        streamedText = plainAssistantText(finalData.message);
        paragraph.textContent = streamedText;
      }
      if (!streamedText) {
        paragraph.textContent = "没能准确识别出照片里的食材或菜品，可以换一张更清楚的图片再试。";
      }
      if (finalData && finalData.recommendations) {
        renderRecipeActions(bubble, finalData.recommendations);
      }
      scrollMessages();
      if (streamedText) speakReply(streamedText, bubble);
      return true;
    } catch (error) {
      const message = error && error.message ? error.message : "";
      if (streamedText) {
        paragraph.textContent = streamedText + "\n\n回答中断：" + (message || "请重试。");
      } else {
        paragraph.textContent = message || "图片没有发出去，请稍后再试。";
      }
      return true;
    }
  }

  async function handleImageFile() {
    const files = imageInput && imageInput.files ? Array.from(imageInput.files) : [];
    if (!files.length) return;
    imageInput.value = "";
    if (busy || imageBusy) return;
    imageBusy = true;
    setBusy(true);
    try {
      for (const file of files) {
        const shouldContinue = await processImageFile(file);
        if (shouldContinue === false) break;
      }
    } finally {
      imageBusy = false;
      setBusy(false);
    }
  }

  async function checkToken() {
    try {
      const response = await fetch("/api/auth/me", { headers: authHeaders() });
      if (!response.ok) {
        showAuth();
        return;
      }
      const me = await response.json();
      await showChat(me.username || "");
    } catch (_error) {
      showAuth();
    }
  }

  loginTab.addEventListener("click", () => setMode("login"));
  registerTab.addEventListener("click", () => setMode("register"));
  authForm.addEventListener("submit", handleAuthSubmit);
  if (imageInput) imageInput.addEventListener("change", () => void handleImageFile());

  function setSidebarOpen(open) {
    if (!sidebarToggleBtn || !sidebarBackdrop) return;
    const isOpen = Boolean(open) && document.body.classList.contains("is-authenticated");
    document.body.classList.toggle("sidebar-open", isOpen);
    sidebarToggleBtn.setAttribute("aria-expanded", String(isOpen));
    sidebarBackdrop.hidden = !isOpen;
    if (isOpen && sidebarCloseBtn) sidebarCloseBtn.focus();
    if (!isOpen && appSidebar && appSidebar.contains(document.activeElement)) sidebarToggleBtn.focus();
  }

  if (sidebarToggleBtn) {
    sidebarToggleBtn.addEventListener("click", () => setSidebarOpen(true));
  }
  if (sidebarCloseBtn) {
    sidebarCloseBtn.addEventListener("click", () => setSidebarOpen(false));
  }
  if (sidebarBackdrop) {
    sidebarBackdrop.addEventListener("click", () => setSidebarOpen(false));
  }
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && document.body.classList.contains("sidebar-open")) {
      setSidebarOpen(false);
    }
  });

  function setDirectionTabs(nextDirection) {
    currentDirection = nextDirection;
    for (const tab of directionTabs) {
      const active = tab.dataset.direction === nextDirection;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-pressed", String(active));
    }
    for (const item of document.querySelectorAll("[data-mode-required]")) {
      item.hidden = item.dataset.modeRequired !== nextDirection;
    }
  }

  async function loadDirection() {
    try {
      const response = await fetch("/api/profile/direction", { headers: authHeaders(), cache: "no-store" });
      if (!response.ok) return;
      const data = await response.json();
      if (data.direction) setDirectionTabs(data.direction);
    } catch (_error) {
      // 方向加载失败时保持默认，不打断聊天。
    }
  }

  function setModeStatus(message, autoClearMs = 5000) {
    if (!modeStatus) return;
    if (modeStatusTimer !== null) {
      window.clearTimeout(modeStatusTimer);
      modeStatusTimer = null;
    }
    modeStatus.textContent = message || "";
    if (message && autoClearMs > 0) {
      modeStatusTimer = window.setTimeout(() => {
        modeStatusTimer = null;
        if (modeStatus.textContent === message) modeStatus.textContent = "";
      }, autoClearMs);
    }
  }

  function showModeGuide(direction) {
    const guide = DIRECTION_GUIDES[direction] || DIRECTION_GUIDES.healthy;
    showEmptyNote(guide.title, guide.text);
  }

  async function resetConversationForDirection(direction) {
    stopSpeaking();
    // Multi-conversation: switching direction starts a fresh draft but keeps old conversations
    // in the sidebar. The new conversation is persisted on the first sent message.
    activeConversationId = null;
    editingConversationId = null;
    clearMessages();
    renderConversations();
    syncConversationChrome();
    showModeGuide(direction);
    return true;
  }

  async function changeDirection(direction) {
    if (directionSwitching) return { ok: false, message: "正在切换，请稍等。" };
    directionSwitching = true;
    const pendingLabel = DIRECTION_LABELS[direction] || "新";
    setModeStatus("正在切换到" + pendingLabel + "模式…", 0);
    try {
      const response = await fetch("/api/profile/direction", {
        method: "POST",
        headers: { ...authHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({ direction }),
      });
      const data = await readJson(response);
      if (!response.ok) throw new Error(errorText(data));
      setDirectionTabs(data.direction);
      const label = DIRECTION_LABELS[data.direction] || "新";
      const cleared = await resetConversationForDirection(data.direction);
      setModeStatus(
        cleared
          ? "已切换到" + label + "模式，并已开启新的对话。"
          : "已切换到" + label + "模式；旧对话清空失败，请刷新后重试。",
        cleared ? 5000 : 0,
      );
      void loadHomeSuggestions();
      return { ok: true };
    } catch (error) {
      const message = (error && error.message) || "切换失败，请稍后重试。";
      setModeStatus(message, 0);
      return { ok: false, message };
    } finally {
      directionSwitching = false;
    }
  }

  async function chooseDirection(nextDirection) {
    if (!DIRECTION_LABELS[nextDirection] || directionSwitching) return;
    if (nextDirection === currentDirection) return;
    // 直接切换；不弹窗、不自动发聊天消息，健身目标等用户主动说时再补。
    await changeDirection(nextDirection);
  }

  for (const tab of directionTabs) {
    tab.addEventListener("click", () => void chooseDirection(tab.dataset.direction || ""));
  }

  chatForm.addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage(messageInput.value);
  });

  messageInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (!busy) sendMessage(messageInput.value);
    }
  });

  voiceBtn.addEventListener("pointerdown", (event) => {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    event.preventDefault();
    startVoiceInput();
  });

  window.addEventListener("pointerup", () => {
    if (voiceState === "starting" || voiceState === "recording") stopVoiceInput();
    if (wsVoiceState === "starting" || wsVoiceState === "recording") stopVoiceWsInput();
  });

  window.addEventListener("pointercancel", () => {
    if (voiceState === "starting" || voiceState === "recording") stopVoiceInput();
    if (wsVoiceState === "starting" || wsVoiceState === "recording") stopVoiceWsInput();
  });

  if (voiceWsBtn) {
    voiceWsBtn.addEventListener("pointerdown", (event) => {
      if (event.pointerType === "mouse" && event.button !== 0) return;
      event.preventDefault();
      startVoiceWsInput();
    });
    voiceWsBtn.addEventListener("keydown", (event) => {
      if ((event.key === " " || event.key === "Enter") && !event.repeat) {
        event.preventDefault();
        startVoiceWsInput();
      }
    });
    voiceWsBtn.addEventListener("keyup", (event) => {
      if (event.key === " " || event.key === "Enter") {
        event.preventDefault();
        if (wsVoiceState === "starting" || wsVoiceState === "recording") stopVoiceWsInput();
      }
    });
  }

  voiceBtn.addEventListener("keydown", (event) => {
    if ((event.key === " " || event.key === "Enter") && !event.repeat) {
      event.preventDefault();
      startVoiceInput();
    }
  });

  voiceBtn.addEventListener("keyup", (event) => {
    if (event.key === " " || event.key === "Enter") {
      event.preventDefault();
      if (voiceState === "starting" || voiceState === "recording") stopVoiceInput();
    }
  });

  document.addEventListener("click", (event) => {
    const chip = event.target instanceof Element ? event.target.closest("[data-prompt]") : null;
    if (!chip) return;
    const prompt = (chip.dataset.prompt || "").trim();
    if (!prompt) return;
    setSidebarOpen(false);
    if (busy) {
      setVoiceStatus("小胜还在回复，请稍等一下再点。");
      return;
    }
    messageInput.value = prompt;
    // 快捷问法是行动按钮：点一下就直接发消息，而不是只把文字填进输入框。
    void sendMessage(prompt);
  });

  async function startNewChat() {
    if (busy) return;
    stopSpeaking();
    activeConversationId = null;
    editingConversationId = null;
    clearMessages();
    renderConversations();
    syncConversationChrome();
    if (document.body.classList.contains("sidebar-open")) setSidebarOpen(false);
    messageInput.focus();
  }

  newChatBtn.addEventListener("click", startNewChat);
  if (memoryToggleBtn) memoryToggleBtn.addEventListener("click", toggleMemoryFromChat);
  if (topbarNewChatBtn) topbarNewChatBtn.addEventListener("click", startNewChat);

  logoutBtn.addEventListener("click", async () => {
    showAuth();
    setMode("login");
    try {
      // Cookie 会话由服务端撤销并清 Cookie；旧版 localStorage token 已被 showAuth 清掉。
      await fetch("/api/auth/logout", { method: "POST" });
    } catch (_error) {
      // The local session is already cleared; retrying logout later is harmless.
    }
  });

  stopSpeakBtn.addEventListener("click", stopSpeaking);
  if (!supportsSynthesis()) autoSpeak = false;
  function syncAutoSpeakSetting() {
    autoSpeak = localStorage.getItem("fridgechef_auto_speak") !== "0";
    if (!autoSpeak) stopSpeaking();
  }
  window.addEventListener("storage", (event) => {
    if (event.key === "fridgechef_auto_speak") syncAutoSpeakSetting();
  });
  window.addEventListener("pageshow", syncAutoSpeakSetting);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) syncAutoSpeakSetting();
  });
  if (recommendationRotator) {
    recommendationRotator.addEventListener("pointerenter", stopCopyRotation);
    recommendationRotator.addEventListener("pointerleave", scheduleCopyRotation);
    recommendationRotator.addEventListener("focusin", stopCopyRotation);
    recommendationRotator.addEventListener("focusout", scheduleCopyRotation);
  }

  function syncViewportSafeBottom() {
    // A non-maximized/full-screen browser window can extend under the Windows taskbar.
    // If the outer window bottom is below the available work area, lift the pinned
    // composer by that overlap instead of letting the taskbar cover it.
    let overlap = 0;
    try {
      const screenTop = Number(window.screenY) || 0;
      const availableHeight = Number(window.screen && window.screen.availHeight) || 0;
      const outerHeight = Number(window.outerHeight) || 0;
      overlap = Math.round(screenTop + outerHeight - availableHeight);
    } catch (_error) {
      overlap = 0;
    }
    if (!Number.isFinite(overlap) || overlap <= 0 || overlap > 160) overlap = 0;
    document.documentElement.style.setProperty("--viewport-safe-bottom", overlap + "px");
  }
  window.addEventListener("resize", syncViewportSafeBottom);
  window.addEventListener("focus", syncViewportSafeBottom);
  syncViewportSafeBottom();
  const tickbar = $("messagesTickbar");
  if (tickbar) {
    tickbar.addEventListener("click", (event) => {
      const rect = tickbar.getBoundingClientRect();
      const ratio = Math.min(1, Math.max(0, (event.clientY - rect.top) / Math.max(1, rect.height)));
      if (legacyPageScroll()) {
        window.scrollTo(0, ratio * (document.scrollingElement.scrollHeight - window.innerHeight));
        return;
      }
      messagesBox.scrollTop = ratio * (messagesBox.scrollHeight - messagesBox.clientHeight);
      syncMessagesTickbar();
    });
  }
  if (messagesBox) messagesBox.addEventListener("scroll", syncMessagesTickbar);
  window.addEventListener("resize", syncMessagesTickbar);
  if (typeof MutationObserver !== "undefined") {
    const tickObserver = new MutationObserver(syncMessagesTickbar);
    if (chatPanel) tickObserver.observe(chatPanel, { attributes: true, attributeFilter: ["class", "hidden"] });
    if (messagesBox) tickObserver.observe(messagesBox, { attributes: true, attributeFilter: ["hidden"] });
  }
  syncMessagesTickbar();

  window.addEventListener("resize", syncEmptyComposerLayout);
  if (typeof ResizeObserver !== "undefined" && chatPanel) {
    const emptyComposerObserver = new ResizeObserver(syncEmptyComposerLayout);
    for (const element of [
      chatPanel,
      messagesBox,
      chatPanel.querySelector(".chat-intro"),
      quickPromptsHeading,
      quickPrompts,
      morePrompts,
      chatPanel.querySelector(".chat-bottom"),
    ]) {
      if (element) emptyComposerObserver.observe(element);
    }
  } else {
    window.addEventListener("load", syncEmptyComposerLayout);
  }
  syncEmptyComposerLayout();

  setMode("login");
  setDirectionTabs("healthy");
  checkToken();
})();
