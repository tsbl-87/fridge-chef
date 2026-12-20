(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  async function readError(response) {
    let data = null;
    try { data = await response.json(); } catch (_error) { /* ignore */ }
    if (data && typeof data.detail === "string") return data.detail;
    if (data && Array.isArray(data.detail)) return data.detail.map((x) => x.msg || "").join("；");
    return "操作没有成功，请稍后再试。";
  }

  async function requestJson(path, options = {}) {
    let response;
    try { response = await fetch(path, options); } catch (_error) { throw new Error("网络开小差了，请稍后再试。"); }
    if (response.status === 401) {
      window.location.href = "/ui";
      throw new Error("请先登录。");
    }
    if (!response.ok) throw new Error(await readError(response));
    return response.status === 204 ? null : response.json();
  }

  function setStatus(el, text, kind) {
    el.textContent = text || "";
    el.classList.toggle("is-error", kind === "error");
    el.classList.toggle("is-success", kind === "success");
  }

  function fmt(value, digits = 1) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
    return Number(value).toFixed(digits).replace(/\.0$/, "");
  }

  function renderNumbers(container, entries) {
    container.textContent = "";
    for (const [label, value] of entries) {
      const card = document.createElement("div");
      card.className = "sdd-number";
      const strong = document.createElement("strong");
      strong.textContent = value;
      const span = document.createElement("span");
      span.textContent = label;
      card.append(strong, span);
      container.appendChild(card);
    }
  }

  function renderRisks(container, flags) {
    container.textContent = "";
    for (const flag of flags || []) {
      const item = document.createElement("div");
      item.className = "sdd-risk";
      item.dataset.level = flag.level || "warning";
      const strong = document.createElement("strong");
      strong.textContent = flag.title || "饮食提醒";
      item.appendChild(strong);
      item.appendChild(document.createTextNode(flag.message || ""));
      container.appendChild(item);
    }
  }

  function fileFrom(input) {
    return input.files && input.files[0] ? input.files[0] : null;
  }

  function mealLabel(value) {
    return { breakfast: "早餐", lunch: "午餐", dinner: "晚餐", snack: "加餐" }[value] || value;
  }

  async function postMeal(body) {
    return requestJson("/api/fitness/meals", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  }

  // ---------------- 营养标签 OCR ----------------
  let ocrData = null;
  const ocrPhoto = $("ocrPhoto");
  const ocrBtn = $("ocrBtn");
  const ocrStatus = $("ocrStatus");
  const ocrResult = $("ocrResult");
  const ocrSaveBtn = $("ocrSaveBtn");

  ocrBtn.addEventListener("click", async () => {
    const file = fileFrom(ocrPhoto);
    if (!file) { setStatus(ocrStatus, "请先选择一张营养成分表照片。", "error"); return; }
    const fd = new FormData();
    fd.append("photo", file);
    fd.append("serving_g", $("ocrServing").value || "100");
    fd.append("meal_type", $("ocrMealType").value);
    const name = $("ocrName").value.trim();
    if (name) fd.append("dish_name", name);
    ocrBtn.disabled = true;
    ocrResult.hidden = true;
    setStatus(ocrStatus, "正在识别营养成分表…", "");
    try {
      const data = await requestJson("/api/vision/ocr", { method: "POST", body: fd });
      if (!data.recognized) {
        ocrData = null;
        setStatus(ocrStatus, data.notice || "没看清营养标签，请重拍或手动输入。", "error");
        return;
      }
      ocrData = data;
      $("ocrResultTitle").textContent = data.food_name + " · 本次 " + fmt(data.serving_g, 0) + " 克";
      const per = data.per_100g;
      const intake = data.intake;
      renderNumbers($("ocrNumbers"), [
        ["每 100g 热量 kcal", fmt(per.calories_kcal, 1)],
        ["每 100g 蛋白质 g", fmt(per.protein_g, 1)],
        ["每 100g 碳水 g", fmt(per.carbs_g, 1)],
        ["每 100g 脂肪 g", fmt(per.fat_g, 1)],
        ["本次热量 kcal", fmt(intake.calories_kcal, 1)],
        ["本次蛋白质 g", fmt(intake.protein_g, 1)],
        ["本次碳水 g", fmt(intake.carbs_g, 1)],
        ["本次脂肪 g", fmt(intake.fat_g, 1)],
        ["本次钠 mg", fmt(intake.sodium_mg, 1)],
        ["本次添加糖 g", fmt(intake.added_sugar_g, 1)],
      ]);
      renderRisks($("ocrRisks"), data.risk_flags || []);
      ocrSaveBtn.disabled = false;
      ocrSaveBtn.textContent = "确认并记入饮食记录";
      ocrResult.hidden = false;
      setStatus(ocrStatus, data.notice || "识别完成，请核对。", "success");
    } catch (error) {
      setStatus(ocrStatus, error.message || "识别失败，请稍后再试。", "error");
    } finally {
      ocrBtn.disabled = false;
    }
  });

  ocrSaveBtn.addEventListener("click", async () => {
    if (!ocrData) return;
    const d = ocrData;
    ocrSaveBtn.disabled = true;
    try {
      const saved = await postMeal({
        dish_name: d.food_name,
        meal_type: $("ocrMealType").value,
        weight_g: d.serving_g,
        calories_kcal: Math.round(Number(d.intake.calories_kcal) || 0),
        protein_g: Number(d.intake.protein_g) || 0,
        carbs_g: Number(d.intake.carbs_g) || 0,
        fat_g: Number(d.intake.fat_g) || 0,
        fiber_g: Number(d.intake.fiber_g) || 0,
        added_sugar_g: Number(d.intake.added_sugar_g) || 0,
        sodium_mg: Number(d.intake.sodium_mg) || 0,
        source: "ocr",
      });
      setStatus(ocrStatus, "已记入" + mealLabel(saved.meal_type) + "：" + saved.dish_name + "。", "success");
      ocrSaveBtn.textContent = "已保存";
    } catch (error) {
      ocrSaveBtn.disabled = false;
      setStatus(ocrStatus, error.message || "保存失败，请稍后再试。", "error");
    }
  });

  // ---------------- 食材新鲜度 ----------------
  let freshData = null;
  const freshBtn = $("freshBtn");
  const freshStatus = $("freshStatus");
  const freshResult = $("freshResult");
  const freshSaveBtn = $("freshSaveBtn");
  freshBtn.addEventListener("click", async () => {
    const file = fileFrom($("freshPhoto"));
    if (!file) { setStatus(freshStatus, "请先选择一张食材照片。", "error"); return; }
    const fd = new FormData();
    fd.append("photo", file);
    freshBtn.disabled = true;
    freshResult.hidden = true;
    setStatus(freshStatus, "正在看食材的新鲜度…", "");
    try {
      const data = await requestJson("/api/vision/freshness", { method: "POST", body: fd });
      if (!data.recognized) {
        freshData = null;
        setStatus(freshStatus, data.notice || "没看清食材，请重拍或手动判断。", "error");
        return;
      }
      freshData = data;
      $("freshResultTitle").textContent = data.food_name + " · " + data.freshness_label;
      const safeText = data.safe_to_eat ? "外观看起来可食用（仍需自行确认）" : "不建议食用";
      let days = "—";
      if (data.remaining_days_min !== null || data.remaining_days_max !== null) {
        days = fmt(data.remaining_days_min, 0) + "–" + fmt(data.remaining_days_max, 0) + " 天";
      }
      renderNumbers($("freshNumbers"), [
        ["新鲜度", data.freshness_label],
        ["评分", data.score === null || data.score === undefined ? "—" : String(data.score)],
        ["食用建议", safeText],
        ["可保存天数", days],
        ["可信度", data.confidence || "—"],
      ]);
      $("freshAdvice").textContent = (data.advice || "") + (data.storage_tip ? " 保存建议：" + data.storage_tip : "");
      freshSaveBtn.hidden = !(data.safe_to_eat && data.freshness_level !== "spoiled");
      freshSaveBtn.disabled = false;
      freshSaveBtn.textContent = "一键加入我的冰箱";
      freshResult.hidden = false;
      setStatus(freshStatus, data.notice || "识别完成。", data.safe_to_eat ? "success" : "error");
    } catch (error) {
      setStatus(freshStatus, error.message || "识别失败，请稍后再试。", "error");
    } finally {
      freshBtn.disabled = false;
    }
  });
  freshSaveBtn.addEventListener("click", async () => {
    if (!freshData) return;
    freshSaveBtn.disabled = true;
    try {
      const item = await requestJson("/api/pantry/items", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: freshData.food_name,
          quantity: Number($("freshQty").value) || 1,
          unit: $("freshUnit").value.trim() || "份",
          category: "食材",
          expires_at: freshData.suggested_expires_at || null,
        }),
      });
      setStatus(freshStatus, "已加入「我的冰箱」：" + item.name + "（" + fmt(item.quantity) + " " + item.unit + "）。", "success");
      freshSaveBtn.textContent = "已加入冰箱";
    } catch (error) {
      freshSaveBtn.disabled = false;
      setStatus(freshStatus, error.message || "加入冰箱失败，请稍后再试。", "error");
    }
  });

  // ---------------- 短视频整餐 ----------------
  let videoData = null;
  const videoBtn = $("videoBtn");
  const videoStatus = $("videoStatus");
  const videoResult = $("videoResult");
  const videoSaveBtn = $("videoSaveBtn");
  videoBtn.addEventListener("click", async () => {
    const file = fileFrom($("videoFile"));
    if (!file) { setStatus(videoStatus, "请先选择一个 10 秒以内的用餐短视频。", "error"); return; }
    const fd = new FormData();
    fd.append("video", file);
    fd.append("meal_type", $("videoMealType").value);
    videoBtn.disabled = true;
    videoResult.hidden = true;
    setStatus(videoStatus, "正在抽帧并识别整餐，可能需要十几秒…", "");
    try {
      const data = await requestJson("/api/vision/video-meal", { method: "POST", body: fd });
      if (!data.recognized) {
        videoData = null;
        setStatus(videoStatus, data.notice || "没从视频里认出食物，请重拍或手动记一餐。", "error");
        return;
      }
      videoData = data;
      $("videoResultTitle").textContent = "识别到 " + data.dishes.length + " 样（共抽 " + data.keyframes.kept_count + " 个去重关键帧）";
      const t = data.totals;
      renderNumbers($("videoNumbers"), [
        ["总热量 kcal", fmt(t.calories_kcal, 1)],
        ["蛋白质 g", fmt(t.protein_g, 1)],
        ["碳水 g", fmt(t.carbs_g, 1)],
        ["脂肪 g", fmt(t.fat_g, 1)],
      ]);
      const list = $("videoDishes");
      list.textContent = "";
      for (const dish of data.dishes) {
        const li = document.createElement("li");
        li.textContent = dish.dish_name + "：" + fmt(dish.calories_kcal, 1) + " kcal / 蛋白 " + fmt(dish.protein_g, 1) + " g（" + dish.seen_frames + " 帧）";
        list.appendChild(li);
      }
      renderRisks($("videoRisks"), data.risk_flags || []);
      videoSaveBtn.disabled = false;
      videoSaveBtn.textContent = "保存为这一餐";
      videoResult.hidden = false;
      setStatus(videoStatus, data.notice || "识别完成，请核对。", "success");
    } catch (error) {
      setStatus(videoStatus, error.message || "视频识别失败，请稍后再试。", "error");
    } finally {
      videoBtn.disabled = false;
    }
  });
  videoSaveBtn.addEventListener("click", async () => {
    if (!videoData) return;
    const d = videoData;
    videoSaveBtn.disabled = true;
    try {
      const t = d.totals;
      const saved = await postMeal({
        dish_name: (d.dish_name || "视频整餐").slice(0, 80),
        meal_type: $("videoMealType").value,
        calories_kcal: Math.round(Number(t.calories_kcal) || 0),
        protein_g: Number(t.protein_g) || 0,
        carbs_g: Number(t.carbs_g) || 0,
        fat_g: Number(t.fat_g) || 0,
        source: "video",
      });
      setStatus(videoStatus, "已记入" + mealLabel(saved.meal_type) + "：" + saved.dish_name + "。", "success");
      videoSaveBtn.textContent = "已保存";
    } catch (error) {
      videoSaveBtn.disabled = false;
      setStatus(videoStatus, error.message || "保存失败，请稍后再试。", "error");
    }
  });

  // ---------------- 餐盘照片记一餐 ----------------
  let photoData = null;
  const mealPhotoBtn = $("mealPhotoBtn");
  const mealPhotoStatus = $("mealPhotoStatus");
  const mealPhotoResult = $("mealPhotoResult");
  const mealPhotoSaveBtn = $("mealPhotoSaveBtn");
  mealPhotoBtn.addEventListener("click", async () => {
    const file = fileFrom($("mealPhoto"));
    if (!file) { setStatus(mealPhotoStatus, "请先选择一张餐盘照片。", "error"); return; }
    const fd = new FormData();
    fd.append("photo", file);
    fd.append("meal_type", $("mealPhotoType").value);
    mealPhotoBtn.disabled = true;
    mealPhotoResult.hidden = true;
    setStatus(mealPhotoStatus, "正在识别和估算…", "");
    try {
      const data = await requestJson("/api/vision/meal-photo", { method: "POST", body: fd });
      if (!data.recognized) {
        photoData = null;
        setStatus(mealPhotoStatus, data.notice || "没认出食物，请重拍或手动输入。", "error");
        return;
      }
      photoData = data;
      $("mealPhotoTitle").textContent = data.dish_name + (data.portion ? " · " + data.portion : "");
      renderNumbers($("mealPhotoNumbers"), [
        ["热量 kcal", fmt(data.calories_kcal, 0)],
        ["蛋白质 g", fmt(data.protein_g, 1)],
        ["碳水 g", fmt(data.carbs_g, 1)],
        ["脂肪 g", fmt(data.fat_g, 1)],
        ["纤维 g", fmt(data.fiber_g, 1)],
        ["钠 mg", fmt(data.sodium_mg, 1)],
        ["GI 估算", data.gi_value === null || data.gi_value === undefined ? "—" : String(data.gi_value)],
      ]);
      renderRisks($("mealPhotoRisks"), data.risk_flags || []);
      mealPhotoSaveBtn.disabled = false;
      mealPhotoSaveBtn.textContent = "保存到饮食记录";
      mealPhotoResult.hidden = false;
      setStatus(mealPhotoStatus, data.notice || "识别完成，请核对。", "success");
    } catch (error) {
      setStatus(mealPhotoStatus, error.message || "识别失败，请稍后再试。", "error");
    } finally {
      mealPhotoBtn.disabled = false;
    }
  });
  mealPhotoSaveBtn.addEventListener("click", async () => {
    if (!photoData) return;
    const d = photoData;
    mealPhotoSaveBtn.disabled = true;
    try {
      const saved = await postMeal({
        dish_name: d.dish_name,
        meal_type: $("mealPhotoType").value,
        calories_kcal: Math.round(Number(d.calories_kcal) || 0),
        protein_g: Number(d.protein_g) || 0,
        carbs_g: Number(d.carbs_g) || 0,
        fat_g: Number(d.fat_g) || 0,
        fiber_g: Number(d.fiber_g) || 0,
        added_sugar_g: Number(d.added_sugar_g) || 0,
        sodium_mg: Number(d.sodium_mg) || 0,
        gi_value: d.gi_value === null || d.gi_value === undefined ? null : Number(d.gi_value),
        purine_level: d.purine_level || null,
        food_groups: d.food_groups || [],
        source: "photo",
      });
      setStatus(mealPhotoStatus, "已记入" + mealLabel(saved.meal_type) + "：" + saved.dish_name + "。", "success");
      mealPhotoSaveBtn.textContent = "已保存";
    } catch (error) {
      mealPhotoSaveBtn.disabled = false;
      setStatus(mealPhotoStatus, error.message || "保存失败，请稍后再试。", "error");
    }
  });
})();
