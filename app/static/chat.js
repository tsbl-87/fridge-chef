(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const TOKEN_KEY = "fridgechef_token";

  const authPanel = $("authPanel");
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
  const voiceBtn = $("voiceBtn");
  const voiceStatus = $("voiceStatus");
  const autoSpeakToggle = $("autoSpeakToggle");
  const stopSpeakBtn = $("stopSpeakBtn");
  const messagesBox = $("messages");
  const newChatBtn = $("newChatBtn");
  const logoutBtn = $("logoutBtn");
  const chatStatus = $("chatStatus");

  let mode = "login";
  let busy = false;
  let token = localStorage.getItem(TOKEN_KEY) || "";
  let speechRecognition = null;
  let listening = false;
  let voiceError = "";
  let voiceTranscript = "";
  let autoSpeak = localStorage.getItem("fridgechef_auto_speak") !== "0";
  let speakingUtterance = null;
  let speakingBubble = null;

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
    return { Authorization: "Bearer " + token };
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
    token = "";
    localStorage.removeItem(TOKEN_KEY);
    abortVoiceInput();
    stopSpeaking();
    setVoiceStatus("");
    chatPanel.hidden = true;
    userBox.hidden = true;
    authPanel.hidden = false;
    messageInput.value = "";
  }

  function scrollMessages() {
    messagesBox.scrollTop = messagesBox.scrollHeight;
  }

  function setVoiceStatus(text) {
    voiceStatus.textContent = text || "";
  }

  function updateVoiceUi() {
    voiceBtn.classList.toggle("is-listening", listening);
    voiceBtn.setAttribute("aria-pressed", String(listening));
    voiceBtn.textContent = listening ? "正在听，松开" : "按住说话";
  }

  function startVoiceInput() {
    if (listening) return;
    if (busy) {
      setVoiceStatus("助手还在回复，请稍等一下再语音输入。");
      return;
    }
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) {
      setVoiceStatus("麦克风不可用，请用文字输入");
      return;
    }
    voiceError = "";
    voiceTranscript = "";
    stopSpeaking();
    let rec;
    try {
      rec = new Recognition();
    } catch (_error) {
      setVoiceStatus("麦克风不可用，请用文字输入");
      return;
    }
    rec.lang = "zh-CN";
    rec.continuous = false;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    rec.onstart = () => {
      listening = true;
      updateVoiceUi();
      setVoiceStatus("正在听，松开按钮结束。");
    };
    rec.onresult = (event) => {
      let finalText = "";
      let interimText = "";
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        const piece = result[0] && result[0].transcript ? result[0].transcript : "";
        if (result.isFinal) finalText += piece;
        else interimText += piece;
      }
      if (finalText.trim()) {
        voiceTranscript = finalText.trim();
        messageInput.value = voiceTranscript;
      } else if (interimText.trim()) {
        messageInput.value = interimText.trim();
      }
    };
    rec.onerror = (event) => {
      if ((event.error || "") === "aborted") return;
      voiceError = "麦克风不可用，请用文字输入";
      setVoiceStatus(voiceError);
    };
    rec.onend = () => {
      listening = false;
      if (speechRecognition === rec) speechRecognition = null;
      updateVoiceUi();
      if (voiceError) {
        setVoiceStatus(voiceError);
      } else if (voiceTranscript) {
        setVoiceStatus("已转成文字，确认后点发送。");
        messageInput.focus();
      } else {
        setVoiceStatus("没有听清，请再试一次或直接用文字输入。");
      }
    };
    speechRecognition = rec;
    try {
      rec.start();
    } catch (_error) {
      speechRecognition = null;
      listening = false;
      updateVoiceUi();
      setVoiceStatus("麦克风不可用，请用文字输入");
    }
  }

  function stopVoiceInput() {
    if (!speechRecognition) return;
    try {
      speechRecognition.stop();
    } catch (_error) {
      // 浏览器已经结束识别时，stop 可能抛错；忽略即可。
    }
  }

  function abortVoiceInput() {
    if (!speechRecognition) return;
    const rec = speechRecognition;
    speechRecognition = null;
    listening = false;
    try {
      rec.abort();
    } catch (_error) {
      // 已经结束的识别器不需要再处理。
    }
    updateVoiceUi();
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

  function speakReply(text, bubble) {
    if (!autoSpeak || !text || !supportsSynthesis()) return;
    stopSpeaking();
    const utterance = new window.SpeechSynthesisUtterance(text);
    utterance.lang = "zh-CN";
    utterance.rate = 1.05;
    utterance.pitch = 1;
    utterance.volume = getTtsVolume();
    try {
      const voices = window.speechSynthesis.getVoices
        ? window.speechSynthesis.getVoices()
        : [];
      const zhVoice = voices.find((voice) => voice.lang && voice.lang.toLowerCase().startsWith("zh"));
      if (zhVoice) utterance.voice = zhVoice;
    } catch (_error) {
      // 有些浏览器拿不到 voice 列表，用默认声音也可以。
    }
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
  }

  function addMessage(role, text) {
    removeEmptyNotes();
    const row = document.createElement("div");
    row.className = "message-row " + (role === "user" ? "is-user" : "is-assistant");

    const roleLabel = document.createElement("div");
    roleLabel.className = "message-role";
    roleLabel.textContent = role === "user" ? "你" : "冰箱助手";

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    const content = document.createElement("p");
    content.textContent = text;
    bubble.appendChild(content);

    row.appendChild(roleLabel);
    row.appendChild(bubble);
    messagesBox.appendChild(row);
    scrollMessages();
    return bubble;
  }

  function setBusy(value) {
    busy = value;
    sendBtn.disabled = value;
    voiceBtn.disabled = value;
    messageInput.disabled = value;
    newChatBtn.disabled = value;
    if (value) stopVoiceInput();
    chatStatus.textContent = value ? "冰箱助手正在想，请稍等。" : "回复完成。";
  }

  function addToolChip(bubble, name, summary, args) {
    const chip = document.createElement("span");
    chip.className = "tool-chip";
    chip.textContent = "工具 " + name + "：" + summary;
    let detail = "";
    try {
      detail = JSON.stringify(args || {});
    } catch (_error) {
      detail = "{}";
    }
    chip.title = "参数：" + detail;
    bubble.insertBefore(chip, bubble.firstChild);
    scrollMessages();
  }

  async function loadHistory() {
    const response = await fetch("/api/chat/history?limit=50", {
      headers: authHeaders(),
    });
    if (response.status === 401) {
      showAuth();
      authError.textContent = "登录已过期，请重新登录。";
      return;
    }
    if (!response.ok) return;
    const rows = await response.json();
    if (!Array.isArray(rows) || rows.length === 0) return;
    removeEmptyNotes();
    for (const row of rows) {
      if (row.role === "user" || row.role === "assistant") {
        addMessage(row.role, row.content || "");
      }
    }
  }

  async function showChat(username) {
    authPanel.hidden = true;
    chatPanel.hidden = false;
    userBox.hidden = false;
    userName.textContent = username || "";
    setVoiceStatus("");
    updateVoiceUi();
    clearMessages();
    showEmptyNote("还没开始聊", "先问一句「今天吃什么」吧。");
    await loadHistory();
    if (!messageInput.value.trim()) applyPromptFromUrl();
    messageInput.focus();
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
      token = data.access_token;
      localStorage.setItem(TOKEN_KEY, token);
      usernameInput.value = "";
      passwordInput.value = "";
      await showChat((data.user && data.user.username) || username);
    } catch (_error) {
      authError.textContent = "网络开小差了，请稍后再试。";
    } finally {
      authSubmit.disabled = false;
    }
  }

  async function handleSse(response, bubble) {
    if (!response.body) throw new Error("浏览器不支持流式读取");
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let finalText = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() || "";
      for (const block of blocks) {
        finalText = handleSseBlock(block, bubble, finalText);
      }
    }
    if (buffer.trim()) {
      finalText = handleSseBlock(buffer, bubble, finalText);
    }
    return finalText;
  }

  function handleSseBlock(block, bubble, finalText) {
    const dataLine = block.split("\n").find((line) => line.startsWith("data:"));
    if (!dataLine) return finalText;
    const raw = dataLine.slice(5).trim();
    if (!raw || raw === "[DONE]") return finalText;
    let data;
    try {
      data = JSON.parse(raw);
    } catch (_error) {
      return finalText;
    }
    const contentParagraph = bubble.querySelector("p");
    if (data.type === "delta") {
      contentParagraph.textContent += data.content || "";
      scrollMessages();
    } else if (data.type === "tool_call") {
      addToolChip(bubble, data.name, data.summary || "", data.args);
    } else if (data.type === "error") {
      const errorLine = document.createElement("div");
      errorLine.className = "message-error";
      errorLine.textContent = data.message || "模型暂时不可用。";
      bubble.appendChild(errorLine);
    } else if (data.type === "final") {
      finalText = data.content || finalText;
      if (finalText) contentParagraph.textContent = finalText;
    }
    scrollMessages();
    return finalText;
  }

  async function sendMessage(text) {
    if (busy) return;
    const message = text.trim();
    if (!message) {
      messageInput.focus();
      return;
    }
    stopSpeaking();
    addMessage("user", message);
    messageInput.value = "";
    setVoiceStatus("");
    const bubble = addMessage("assistant", "");
    setBusy(true);
    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { ...authHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({ message }),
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
      await handleSse(response, bubble);
      if (!bubble.querySelector("p").textContent.trim()) {
        bubble.querySelector("p").textContent = "我暂时没有组织好回答，换个说法再试试。";
      }
      const replyText = bubble.querySelector("p").textContent.trim();
      speakReply(replyText, bubble);
    } catch (error) {
      const errorLine = document.createElement("div");
      errorLine.className = "message-error";
      errorLine.textContent = error.message || "网络开小差了，请稍后再试。";
      bubble.appendChild(errorLine);
    } finally {
      setBusy(false);
      messageInput.focus();
    }
  }

  async function checkToken() {
    if (!token) return;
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
    if (speechRecognition) stopVoiceInput();
  });

  window.addEventListener("pointercancel", () => {
    if (speechRecognition) stopVoiceInput();
  });

  voiceBtn.addEventListener("keydown", (event) => {
    if ((event.key === " " || event.key === "Enter") && !event.repeat) {
      event.preventDefault();
      startVoiceInput();
    }
  });

  voiceBtn.addEventListener("keyup", (event) => {
    if (event.key === " " || event.key === "Enter") {
      event.preventDefault();
      stopVoiceInput();
    }
  });

  document.querySelectorAll(".prompt-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      messageInput.value = chip.dataset.prompt || "";
      messageInput.focus();
    });
  });

  newChatBtn.addEventListener("click", async () => {
    if (busy) return;
    if (!window.confirm("清空聊天记录并开始新对话？")) return;
    stopSpeaking();
    try {
      const response = await fetch("/api/chat/history", {
        method: "DELETE",
        headers: authHeaders(),
      });
      if (!response.ok) throw new Error("清空失败");
      clearMessages();
      showEmptyNote("新的一页", "想问点什么？");
      messageInput.focus();
    } catch (_error) {
      chatStatus.textContent = "清空聊天记录失败，请稍后重试。";
    }
  });

  logoutBtn.addEventListener("click", () => {
    showAuth();
    setMode("login");
  });

  autoSpeakToggle.addEventListener("change", () => {
    autoSpeak = autoSpeakToggle.checked;
    localStorage.setItem("fridgechef_auto_speak", autoSpeak ? "1" : "0");
    if (!autoSpeak) stopSpeaking();
  });
  stopSpeakBtn.addEventListener("click", stopSpeaking);
  if (!supportsSynthesis()) {
    autoSpeak = false;
    autoSpeakToggle.checked = false;
    autoSpeakToggle.disabled = true;
  } else {
    autoSpeakToggle.checked = autoSpeak;
  }

  setMode("login");
  checkToken();
})();
