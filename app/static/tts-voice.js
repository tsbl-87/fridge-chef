/* 全站朗读统一选择：优先中文甜美女声（晓晓/晓伊/瑶瑶/慧慧），避免默认落到男声。 */
(() => {
  "use strict";
  const PREFERENCES = [
    /xiaoxiao|晓晓|xiaoyi|晓伊/i,
    /yaoyao|瑶瑶/i,
    /meijia|美佳|tingting|婷婷|xiaohan|晓涵|xiaomo|晓墨/i,
    /huihui|慧慧|female|女声/i,
  ];
  const MALE_VOICE = /kangkang|康康|yunxi|云希|yunjian|云健|david|mark|george|ravi|\bmale\b|\b男声\b/i;

  function score(voice) {
    const name = String(voice.name || "") + " " + String(voice.voiceURI || "");
    const lang = String(voice.lang || "").toLowerCase();
    const lower = name.toLowerCase();
    if (!(lang.startsWith("zh") || lang.startsWith("cmn") || /chinese|中文|普通话|國語|国语/.test(name))) return -Infinity;
    if (MALE_VOICE.test(lower)) return -1000;
    let result = 0;
    for (let index = 0; index < PREFERENCES.length; index += 1) {
      if (PREFERENCES[index].test(lower)) {
        result = 100 - index * 10;
        break;
      }
    }
    return result + (voice.localService ? 1 : 0);
  }

  function pick(voices) {
    let best = null;
    let bestScore = -Infinity;
    for (const voice of voices || []) {
      const current = score(voice);
      if (current > bestScore) {
        best = voice;
        bestScore = current;
      }
    }
    return best;
  }

  function apply(utterance) {
    try {
      const synth = window.speechSynthesis;
      const voices = typeof synth.getVoices === "function" ? synth.getVoices() : [];
      const chosen = pick(voices);
      if (chosen) utterance.voice = chosen;
      // 轻微提高音高，保留甜美、自然、不尖锐的听感。
      utterance.pitch = Math.max(Number(utterance.pitch) || 1, 1.08);
    } catch (_error) {
      // 没有可用声音时交给浏览器默认声音。
    }
  }

  const synth = window.speechSynthesis;
  if (synth && typeof synth.addEventListener === "function") {
    const warm = () => {
      try { synth.getVoices(); } catch (_error) {}
    };
    warm();
    synth.addEventListener("voiceschanged", warm);
  }
  window.fridgechefVoice = { pick, apply };
})();
