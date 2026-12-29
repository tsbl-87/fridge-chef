(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const input = $("dishPhotoInput");
  const button = $("recognizeDishBtn");
  const status = $("dishPhotoStatus");
  const target = $("extraIngredients");
  const fileName = $("dishPhotoFileName");
  const preview = $("dishPhotoPreview");
  const previewImage = $("dishPhotoPreviewImg");
  if (!input || !button || !status || !target) return;
  let previewUrl = "";

  function clearPreview() {
    if (previewImage) previewImage.removeAttribute("src");
    if (preview) preview.hidden = true;
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
      previewUrl = "";
    }
  }

  function syncPreview() {
    clearPreview();
    const file = input.files && input.files[0];
    if (!file || !preview || !previewImage) return;
    previewUrl = URL.createObjectURL(file);
    previewImage.src = previewUrl;
    previewImage.alt = "待识别的菜图预览：" + file.name;
    preview.hidden = false;
  }

  function syncFileName() {
    if (!fileName) return;
    const file = input.files && input.files[0];
    fileName.textContent = file ? file.name : "尚未选择菜图";
    syncPreview();
  }

  function readAsDataUrl(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("读图失败"));
      reader.readAsDataURL(file);
    });
  }

  function message(data, fallback) {
    if (data && typeof data.detail === "string") return data.detail;
    if (data && typeof data.message === "string") return data.message;
    return fallback;
  }

  async function recognize() {
    const file = input.files && input.files[0];
    if (!file) {
      status.textContent = "请先选择一张菜图。";
      return;
    }
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
      status.textContent = "只支持 JPG、PNG 或 WebP 图片。";
      return;
    }
    if (file.size > 8 * 1024 * 1024) {
      status.textContent = "图片不能超过 8 MB。";
      return;
    }
    button.disabled = true;
    status.textContent = "正在识别菜图…";
    try {
      const imageBase64 = await readAsDataUrl(file);
      const response = await fetch("/api/recipes/recognize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ image_base64: imageBase64, mime_type: file.type, limit: 3 }),
      });
      let data = null;
      try { data = await response.json(); } catch (_error) { data = null; }
      if (response.status === 401) {
        status.textContent = "请先在聊天页登录，再回来识别菜图。";
        return;
      }
      if (!response.ok) {
        status.textContent = message(data, "识别失败了，请稍后再试。");
        return;
      }
      if (!data || !data.recognized || !Array.isArray(data.main_ingredients) || !data.main_ingredients.length) {
        status.textContent = message(data, "没认出这道菜，请换一张更清楚的图片，或手动填写食材。");
        return;
      }
      target.value = data.main_ingredients.join("、");
      target.dispatchEvent(new Event("input", { bubbles: true }));
      const dish = data.dish_name ? `「${data.dish_name}」` : "";
      status.textContent = `识别到${dish}：${data.main_ingredients.join("、")}。已填入下方食材框，可以改。`;
    } catch (_error) {
      status.textContent = "识别失败了，请稍后再试。";
    } finally {
      button.disabled = false;
    }
  }

  input.addEventListener("change", () => {
    status.textContent = "";
    syncFileName();
  });
  window.addEventListener("pagehide", clearPreview);
  button.addEventListener("click", recognize);
})();
