/* 浏览器语音识别兜底：服务端没有 Windows 离线语音引擎时，由浏览器提供识别。
 * 注意：浏览器语音识别通常由浏览器厂商的在线服务完成，需要联网；本文件不录制或上传服务器。 */
(() => {
  "use strict";

  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;

  function isSupported() {
    return typeof Recognition === "function";
  }

  function errorMessage(code) {
    switch (code) {
      case "not-allowed":
      case "service-not-allowed":
        return "麦克风权限被拒绝，或浏览器不允许使用在线语音识别。";
      case "audio-capture":
        return "没有检测到可用的麦克风。";
      case "no-speech":
        return "没有听清，请再说一次。";
      case "network":
        return "浏览器在线语音识别连不上服务，请检查网络，或直接用文字输入。";
      case "language-not-supported":
        return "浏览器不支持中文语音识别，请用文字输入。";
      case "aborted":
        return "语音识别已取消。";
      default:
        return "浏览器语音识别失败，请用文字输入。";
    }
  }

  function start(options = {}) {
    if (!isSupported()) throw new Error("browser speech recognition unavailable");
    const recognition = new Recognition();
    recognition.lang = options.lang || "zh-CN";
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    let ended = false;
    let abortedByCaller = false;
    let finalText = "";
    let interimText = "";
    let lastError = "";

    recognition.onstart = () => {
      if (!ended && !abortedByCaller && options.onStart) options.onStart();
    };
    recognition.onresult = (event) => {
      if (ended || abortedByCaller) return;
      finalText = "";
      interimText = "";
      for (let index = 0; index < event.results.length; index += 1) {
        const result = event.results[index];
        const text = result[0] && result[0].transcript ? result[0].transcript : "";
        if (result.isFinal) finalText += text;
        else interimText += text;
      }
      if (options.onInterim) options.onInterim(finalText, interimText);
    };
    recognition.onerror = (event) => {
      if (ended || abortedByCaller) return;
      lastError = (event && event.error) || "unknown";
      if (options.onError) {
        options.onError({ code: lastError, message: errorMessage(lastError) });
      }
    };
    recognition.onend = () => {
      if (ended) return;
      ended = true;
      if (abortedByCaller) return;
      if (lastError) {
        if (options.onEnd) options.onEnd();
        return;
      }
      const text = (finalText + interimText).trim() || (finalText || interimText).trim();
      if (options.onResult) options.onResult(text);
    };
    recognition.start();
    return {
      stop() {
        if (ended) return;
        try {
          recognition.stop();
        } catch (_error) {
          // 浏览器已经结束时 stop 可能抛错，忽略。
        }
      },
      abort() {
        if (ended) return;
        abortedByCaller = true;
        ended = true;
        try {
          recognition.abort();
        } catch (_error) {
          // 已结束或被浏览器回收时无需处理。
        }
      },
    };
  }

  window.FridgeChefBrowserSpeech = {
    isSupported,
    errorMessage,
    start,
  };
})();
