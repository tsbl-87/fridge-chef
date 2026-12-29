/* 麦克风选择：优先真实输入设备，避免默认落到远程/虚拟声卡；指定设备失败时退回系统默认。 */
(() => {
  "use strict";

  const VIRTUAL_DEVICE = /(todesk|virtual|remote|dummy|vb-audio|voicemeeter|screen capture)/i;

  function pickAudioInputId(devices) {
    const inputs = (Array.isArray(devices) ? devices : [])
      .filter((device) => device && device.kind === "audioinput" && device.deviceId);
    if (!inputs.length) return "";
    const physical = inputs.find((device) => !VIRTUAL_DEVICE.test(String(device.label || "")));
    return String((physical || inputs[0]).deviceId || "");
  }

  async function openMicrophone() {
    const media = navigator.mediaDevices;
    if (!media || typeof media.getUserMedia !== "function") {
      throw new Error("microphone unavailable");
    }
    let deviceId = "";
    if (typeof media.enumerateDevices === "function") {
      try {
        deviceId = pickAudioInputId(await media.enumerateDevices());
      } catch (_error) {
        // 枚举失败不阻塞录音，继续用系统默认输入。
      }
    }
    if (deviceId) {
      try {
        return await media.getUserMedia({ audio: { deviceId: { exact: deviceId } } });
      } catch (_error) {
        // 设备被占用或已拔出时退回默认麦克风。
      }
    }
    return media.getUserMedia({ audio: true });
  }

  window.FridgeChefAudioInput = {
    pickAudioInputId,
    openMicrophone,
  };
})();
