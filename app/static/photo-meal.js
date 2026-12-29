(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const input = $("photoInput");
  const estimateBtn = $("photoEstimateBtn");
  const statusBox = $("photoStatus");
  const draftBox = $("photoDraft");
  const confirmBtn = $("photoConfirmBtn");
  const confirmStatus = $("photoConfirmStatus");
  const fileName = $("photoFileName");
  const preview = $("photoPreview");
  const previewImage = $("photoPreviewImg");
  if (!input || !estimateBtn || !draftBox || !confirmBtn) return;

  const CONFIDENCE = { low: "低", medium: "中", high: "高" };
  let draft = null;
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
    previewImage.alt = "餐盘照片预览：" + file.name;
    preview.hidden = false;
  }

  function message(data, fallback) {
    if (data && typeof data.detail === "string") return data.detail;
    if (data && data.message) return data.message;
    return fallback;
  }

  async function parse(response) {
    try { return await response.json(); } catch (_error) { return null; }
  }

  function resetDraft(text) {
    draft = null;
    draftBox.hidden = true;
    confirmStatus.textContent = "";
    if (typeof text === "string") statusBox.textContent = text;
  }

  function syncFileName() {
    if (!fileName) return;
    const file = input.files && input.files[0];
    fileName.textContent = file ? file.name : "尚未选择照片";
    syncPreview();
  }

  async function estimate() {
    const file = input.files && input.files[0];
    if (!file) {
      statusBox.textContent = "请先选择一张餐盘照片。";
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      statusBox.textContent = "图片不能超过 10 MB。";
      return;
    }
    estimateBtn.disabled = true;
    statusBox.textContent = "正在估算这一盘…";
    try {
      const form = new FormData();
      form.append("photo", file);
      const response = await fetch("/api/fitness/meals/estimate", {
        method: "POST",
        body: form,
      });
      const data = await parse(response);
      if (response.status === 401) {
        resetDraft("请先在聊天页登录，再回来拍照记餐。");
        return;
      }
      if (!response.ok) {
        resetDraft(message(data, "估算失败了，请稍后再试。"));
        return;
      }
      if (!data || !data.recognized) {
        resetDraft((data && data.notice) || "没认出食物，请重拍或手动输入");
        return;
      }
      draft = data;
      $("photoDishName").textContent = data.dish_name || "未命名";
      $("photoPortion").textContent = data.portion ? `（${data.portion}）` : "";
      $("photoNumbers").textContent =
        `约 ${data.calories_kcal} kcal · 蛋白 ${data.protein_g} g`;
      $("photoConfidence").textContent =
        `${data.disclaimer || "AI 粗估（误差未校准），仅供参考"} · 置信度：${CONFIDENCE[data.confidence] || data.confidence || "—"}`;
      draftBox.hidden = false;
      confirmStatus.textContent = "";
      statusBox.textContent = "估算完成，请确认份量后记下这餐。";
    } catch (_error) {
      resetDraft("估算失败了，请稍后再试。");
    } finally {
      estimateBtn.disabled = false;
    }
  }

  async function confirm() {
    if (!draft) return;
    const servings = Number($("photoServings").value);
    if (!Number.isFinite(servings) || servings < 0.1 || servings > 20) {
      confirmStatus.textContent = "份数要在 0.1–20 之间。";
      return;
    }
    confirmBtn.disabled = true;
    confirmStatus.textContent = "正在记下这餐…";
    try {
      const response = await fetch("/api/fitness/meals", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          estimated: {
            dish_name: draft.dish_name,
            calories_kcal: draft.calories_kcal,
            protein_g: draft.protein_g,
          },
          meal_type: $("photoMealType").value,
          servings,
        }),
      });
      const data = await parse(response);
      if (response.status === 401) {
        confirmStatus.textContent = "登录状态已过期，请重新登录后再记。";
        return;
      }
      if (!response.ok) {
        confirmStatus.textContent = message(data, "记餐失败了，请稍后再试。");
        return;
      }
      confirmStatus.textContent = "已记下这一餐，进度已更新。";
      window.location.reload();
    } catch (_error) {
      confirmStatus.textContent = "记餐失败了，请稍后再试。";
    } finally {
      confirmBtn.disabled = false;
    }
  }

  input.addEventListener("change", () => {
    resetDraft("");
    syncFileName();
  });
  window.addEventListener("pagehide", clearPreview);
  estimateBtn.addEventListener("click", estimate);
  confirmBtn.addEventListener("click", confirm);
})();
