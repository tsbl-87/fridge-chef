(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  function tr(source, params) {
    if (window.FridgeChefI18n) return window.FridgeChefI18n.t(source, params);
    if (!params) return source;
    return source.replace(/\{(\w+)\}/g, (match, key) => (
      Object.prototype.hasOwnProperty.call(params, key) ? String(params[key]) : match
    ));
  }

  async function readError(response) {
    let data = null;
    try { data = await response.json(); } catch (_error) { /* ignore */ }
    if (data && typeof data.detail === "string") return data.detail;
    if (data && Array.isArray(data.detail)) return data.detail.map((x) => x.msg || "").join("；");
    return tr("操作没有成功，请稍后再试。");
  }

  async function requestJson(path, options = {}) {
    let response;
    try { response = await fetch(path, options); } catch (_error) { throw new Error(tr("网络开小差了，请稍后再试。")); }
    if (response.status === 401) {
      window.location.href = "/ui";
      throw new Error(tr("请先登录。"));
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

  function textValue(id, value) {
    return value === null || value === undefined ? "" : String(value);
  }

  function setSelect(id, value) {
    const select = $(id);
    if (Array.from(select.options).some((option) => option.value === value)) select.value = value;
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
      strong.textContent = flag.title || tr("饮食提醒");
      item.appendChild(strong);
      item.appendChild(document.createTextNode(flag.message || ""));
      container.appendChild(item);
    }
  }

  function fileFrom(input) {
    return input.files && input.files[0] ? input.files[0] : null;
  }

  function mealLabel(value) {
    return {
      breakfast: tr("早餐"),
      lunch: tr("午餐"),
      dinner: tr("晚餐"),
      snack: tr("加餐"),
    }[value] || value;
  }

  function requireConsent(statusEl) {
    const consent = $("visionConsent");
    if (consent && !consent.checked) {
      setStatus(statusEl, tr("请先勾选同意：上传的照片或视频会发送至第三方视觉模型处理。"), "error");
      consent.focus();
      return false;
    }
    return true;
  }

  function readText(id, label, maxLength) {
    const input = $(id);
    const value = input.value.trim();
    if (!value) {
      input.focus();
      throw new Error(tr("请填写“{field}”。", { field: tr(label) }));
    }
    if (maxLength && value.length > maxLength) {
      input.focus();
      throw new Error(tr("“{field}”不能超过 {max} 个字符。", { field: tr(label), max: maxLength }));
    }
    return value;
  }

  function readNumber(id, label, { min = 0, max = Number.POSITIVE_INFINITY, required = true } = {}) {
    const input = $(id);
    const raw = input.value.trim();
    if (!raw) {
      if (!required) return null;
      input.focus();
      throw new Error(tr("请填写“{field}”。", { field: tr(label) }));
    }
    const value = Number(raw);
    if (!Number.isFinite(value) || value < min || value > max) {
      input.focus();
      throw new Error(tr("请检查“{field}”：需要填写有效数值。", { field: tr(label) }));
    }
    return value;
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
    if (!requireConsent(ocrStatus)) return;
    const file = fileFrom(ocrPhoto);
    if (!file) { setStatus(ocrStatus, tr("请先选择一张营养成分表照片。"), "error"); return; }
    const fd = new FormData();
    fd.append("photo", file);
    fd.append("serving_g", $("ocrServing").value || "100");
    fd.append("meal_type", $("ocrMealType").value);
    const name = $("ocrName").value.trim();
    if (name) fd.append("dish_name", name);
    ocrBtn.disabled = true;
    ocrResult.hidden = true;
    setStatus(ocrStatus, tr("正在识别营养成分表…"), "");
    try {
      const data = await requestJson("/api/vision/ocr", { method: "POST", body: fd });
      if (!data.recognized) {
        ocrData = null;
        setStatus(ocrStatus, tr(data.notice || "没看清营养标签，请重拍或手动输入。"), "error");
        return;
      }
      ocrData = data;
      $("ocrResultTitle").textContent = tr("{food} · 本次 {grams} 克", {
        food: data.food_name,
        grams: fmt(data.serving_g, 0),
      });
      const per = data.per_100g || {};
      const intake = data.intake || {};
      renderNumbers($("ocrNumbers"), [
        [tr("每 100g 热量 kcal"), fmt(per.calories_kcal, 1)],
        [tr("每 100g 蛋白质 g"), fmt(per.protein_g, 1)],
        [tr("每 100g 碳水 g"), fmt(per.carbs_g, 1)],
        [tr("每 100g 脂肪 g"), fmt(per.fat_g, 1)],
        [tr("本次热量 kcal"), fmt(intake.calories_kcal, 1)],
        [tr("本次蛋白质 g"), fmt(intake.protein_g, 1)],
        [tr("本次碳水 g"), fmt(intake.carbs_g, 1)],
        [tr("本次脂肪 g"), fmt(intake.fat_g, 1)],
        [tr("本次钠 mg"), fmt(intake.sodium_mg, 1)],
        [tr("本次添加糖 g"), fmt(intake.added_sugar_g, 1)],
      ]);
      renderRisks($("ocrRisks"), data.risk_flags || []);
      $("ocrEditName").value = textValue("ocrEditName", data.food_name);
      setSelect("ocrEditMealType", $("ocrMealType").value);
      $("ocrEditServing").value = textValue("ocrEditServing", data.serving_g);
      $("ocrEditCalories").value = textValue("ocrEditCalories", intake.calories_kcal);
      $("ocrEditProtein").value = textValue("ocrEditProtein", intake.protein_g);
      $("ocrEditCarbs").value = textValue("ocrEditCarbs", intake.carbs_g);
      $("ocrEditFat").value = textValue("ocrEditFat", intake.fat_g);
      $("ocrEditSodium").value = textValue("ocrEditSodium", intake.sodium_mg);
      $("ocrEditAddedSugar").value = textValue("ocrEditAddedSugar", intake.added_sugar_g);
      ocrSaveBtn.disabled = false;
      ocrSaveBtn.textContent = tr("确认并记入饮食记录");
      ocrResult.hidden = false;
      setStatus(
        ocrStatus,
        tr(data.notice || "识别完成；保存前可核对/修改菜名、份量、餐次和营养值。"),
        "success",
      );
    } catch (error) {
      setStatus(ocrStatus, error.message || tr("识别失败，请稍后再试。"), "error");
    } finally {
      ocrBtn.disabled = false;
    }
  });

  ocrSaveBtn.addEventListener("click", async () => {
    if (!ocrData) return;
    const d = ocrData;
    try {
      const dish_name = readText("ocrEditName", "菜名", 80);
      const meal_type = $("ocrEditMealType").value;
      const serving = readNumber("ocrEditServing", "本次份量（克）", { min: 1, max: 5000 });
      const calories = readNumber("ocrEditCalories", "本次热量（kcal）", { min: 0, max: 5000 });
      const protein = readNumber("ocrEditProtein", "蛋白质（g）", { min: 0, max: 500 });
      const carbs = readNumber("ocrEditCarbs", "碳水（g）", { min: 0, max: 1000 });
      const fat = readNumber("ocrEditFat", "脂肪（g）", { min: 0, max: 1000 });
      const sodium = readNumber("ocrEditSodium", "钠（mg）", { min: 0, max: 20000, required: false });
      const addedSugar = readNumber("ocrEditAddedSugar", "添加糖（g）", { min: 0, max: 1000, required: false });
      ocrSaveBtn.disabled = true;
      const saved = await postMeal({
        dish_name,
        meal_type,
        weight_g: serving,
        calories_kcal: Math.round(calories),
        protein_g: protein,
        carbs_g: carbs,
        fat_g: fat,
        fiber_g: Number((d.intake || {}).fiber_g) || 0,
        added_sugar_g: addedSugar === null ? 0 : addedSugar,
        sodium_mg: sodium === null ? 0 : sodium,
        source: "ocr",
      });
      setStatus(
        ocrStatus,
        tr("已记入{meal}：{dish}。", { meal: mealLabel(saved.meal_type), dish: saved.dish_name }),
        "success",
      );
      ocrSaveBtn.textContent = tr("已保存");
    } catch (error) {
      ocrSaveBtn.disabled = false;
      setStatus(ocrStatus, error.message || tr("保存失败，请稍后再试。"), "error");
    }
  });

  // ---------------- 食材新鲜度 ----------------
  let freshData = null;
  const freshBtn = $("freshBtn");
  const freshStatus = $("freshStatus");
  const freshResult = $("freshResult");
  const freshSaveBtn = $("freshSaveBtn");
  const freshAddToPantry = $("freshAddToPantry");

  freshAddToPantry.addEventListener("change", () => {
    if (!freshData) return;
    freshSaveBtn.disabled = !freshAddToPantry.checked;
    setStatus(
      freshStatus,
      freshAddToPantry.checked
        ? tr("已勾选加入我的冰箱，可继续核对后保存。")
        : tr("已取消“加入我的冰箱”；重新勾选后可保存。"),
      "",
    );
  });

  freshBtn.addEventListener("click", async () => {
    if (!requireConsent(freshStatus)) return;
    const file = fileFrom($("freshPhoto"));
    if (!file) { setStatus(freshStatus, tr("请先选择一张食材照片。"), "error"); return; }
    const fd = new FormData();
    fd.append("photo", file);
    freshBtn.disabled = true;
    freshResult.hidden = true;
    setStatus(freshStatus, tr("正在看食材的新鲜度…"), "");
    try {
      const data = await requestJson("/api/vision/freshness", { method: "POST", body: fd });
      if (!data.recognized) {
        freshData = null;
        setStatus(freshStatus, tr(data.notice || "没看清食材，请重拍或手动判断。"), "error");
        return;
      }
      freshData = data;
      $("freshResultTitle").textContent = tr("{food} · {label}", {
        food: data.food_name,
        label: tr(data.freshness_label),
      });
      const safeText = data.safe_to_eat ? tr("外观看起来可食用（仍需自行确认）") : tr("不建议食用");
      let days = "—";
      if (data.remaining_days_min !== null || data.remaining_days_max !== null) {
        days = fmt(data.remaining_days_min, 0) + "–" + fmt(data.remaining_days_max, 0) + " " + tr("天");
      }
      renderNumbers($("freshNumbers"), [
        [tr("新鲜度"), tr(data.freshness_label)],
        [tr("评分"), data.score === null || data.score === undefined ? "—" : String(data.score)],
        [tr("食用建议"), safeText],
        [tr("可保存天数"), days],
        [tr("可信度"), data.confidence || "—"],
      ]);
      $("freshAdvice").textContent = (data.advice || "") + (data.storage_tip ? " " + tr("保存建议：") + data.storage_tip : "");
      $("freshEditName").value = textValue("freshEditName", data.food_name);
      $("freshEditQty").value = textValue("freshEditQty", $("freshQty").value || 1);
      $("freshEditUnit").value = textValue("freshEditUnit", $("freshUnit").value.trim() || tr("份"));
      freshAddToPantry.checked = true;
      freshSaveBtn.hidden = !(data.safe_to_eat && data.freshness_level !== "spoiled");
      freshSaveBtn.disabled = false;
      freshSaveBtn.textContent = tr("一键加入我的冰箱");
      freshResult.hidden = false;
      setStatus(
        freshStatus,
        tr(data.notice || "识别完成；保存前可核对/修改名称、数量和单位。"),
        data.safe_to_eat ? "success" : "error",
      );
    } catch (error) {
      setStatus(freshStatus, error.message || tr("识别失败，请稍后再试。"), "error");
    } finally {
      freshBtn.disabled = false;
    }
  });

  freshSaveBtn.addEventListener("click", async () => {
    if (!freshData) return;
    if (!freshAddToPantry.checked) {
      setStatus(freshStatus, tr("请先勾选“加入我的冰箱”，或取消本次保存。"), "error");
      freshAddToPantry.focus();
      return;
    }
    try {
      const name = readText("freshEditName", "保存名称", 50);
      const quantity = readNumber("freshEditQty", "保存数量", { min: 0.1, max: 10000 });
      const unit = readText("freshEditUnit", "保存单位", 20);
      freshSaveBtn.disabled = true;
      const item = await requestJson("/api/pantry/items", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name,
          quantity,
          unit,
          category: "食材",
          expires_at: freshData.suggested_expires_at || null,
        }),
      });
      setStatus(
        freshStatus,
        tr("已加入「我的冰箱」：{name}（{quantity} {unit}）。", {
          name: item.name,
          quantity: fmt(item.quantity),
          unit: item.unit,
        }),
        "success",
      );
      freshSaveBtn.textContent = tr("已加入冰箱");
    } catch (error) {
      freshSaveBtn.disabled = false;
      setStatus(freshStatus, error.message || tr("加入冰箱失败，请稍后再试。"), "error");
    }
  });

  // ---------------- 短视频整餐 ----------------
  let videoData = null;
  const videoBtn = $("videoBtn");
  const videoStatus = $("videoStatus");
  const videoResult = $("videoResult");
  const videoSaveBtn = $("videoSaveBtn");

  videoBtn.addEventListener("click", async () => {
    if (!requireConsent(videoStatus)) return;
    const file = fileFrom($("videoFile"));
    if (!file) { setStatus(videoStatus, tr("请先选择一个 10 秒以内的用餐短视频。"), "error"); return; }
    const fd = new FormData();
    fd.append("video", file);
    fd.append("meal_type", $("videoMealType").value);
    videoBtn.disabled = true;
    videoResult.hidden = true;
    setStatus(videoStatus, tr("正在抽帧并识别整餐，可能需要十几秒…"), "");
    try {
      const data = await requestJson("/api/vision/video-meal", { method: "POST", body: fd });
      if (!data.recognized) {
        videoData = null;
        setStatus(videoStatus, tr(data.notice || "没从视频里认出食物，请重拍或手动记一餐。"), "error");
        return;
      }
      videoData = data;
      const kept = (data.keyframes || {}).kept_count;
      $("videoResultTitle").textContent = tr("识别到 {count} 样（共抽 {frames} 个去重关键帧）", {
        count: (data.dishes || []).length,
        frames: kept === undefined ? "—" : kept,
      });
      const t = data.totals || {};
      renderNumbers($("videoNumbers"), [
        [tr("总热量 kcal"), fmt(t.calories_kcal, 1)],
        [tr("蛋白质 g"), fmt(t.protein_g, 1)],
        [tr("碳水 g"), fmt(t.carbs_g, 1)],
        [tr("脂肪 g"), fmt(t.fat_g, 1)],
      ]);
      const list = $("videoDishes");
      list.textContent = "";
      for (const dish of data.dishes || []) {
        const li = document.createElement("li");
        li.textContent = tr("{dish}：{calories} kcal / 蛋白 {protein} g（{frames} 帧）", {
          dish: dish.dish_name,
          calories: fmt(dish.calories_kcal, 1),
          protein: fmt(dish.protein_g, 1),
          frames: dish.seen_frames,
        });
        list.appendChild(li);
      }
      renderRisks($("videoRisks"), data.risk_flags || []);
      $("videoEditName").value = textValue("videoEditName", data.dish_name || "视频整餐");
      setSelect("videoEditMealType", $("videoMealType").value);
      $("videoEditServings").value = "1";
      $("videoEditCalories").value = textValue("videoEditCalories", t.calories_kcal);
      $("videoEditProtein").value = textValue("videoEditProtein", t.protein_g);
      $("videoEditCarbs").value = textValue("videoEditCarbs", t.carbs_g);
      $("videoEditFat").value = textValue("videoEditFat", t.fat_g);
      videoSaveBtn.disabled = false;
      videoSaveBtn.textContent = tr("保存为这一餐");
      videoResult.hidden = false;
      setStatus(
        videoStatus,
        tr(data.notice || "识别完成；保存前可核对/修改菜名、餐次、份量和营养值。"),
        "success",
      );
    } catch (error) {
      setStatus(videoStatus, error.message || tr("视频识别失败，请稍后再试。"), "error");
    } finally {
      videoBtn.disabled = false;
    }
  });

  videoSaveBtn.addEventListener("click", async () => {
    if (!videoData) return;
    const d = videoData;
    try {
      const dish_name = readText("videoEditName", "菜名", 80);
      const meal_type = $("videoEditMealType").value;
      const servings = readNumber("videoEditServings", "份量（份）", { min: 0.1, max: 20 });
      const calories = readNumber("videoEditCalories", "总热量（kcal）", { min: 0, max: 5000 });
      const protein = readNumber("videoEditProtein", "蛋白质（g）", { min: 0, max: 500 });
      const carbs = readNumber("videoEditCarbs", "碳水（g）", { min: 0, max: 1000 });
      const fat = readNumber("videoEditFat", "脂肪（g）", { min: 0, max: 1000 });
      const payload = {
        dish_name,
        meal_type,
        servings,
        calories_kcal: Math.round(calories),
        protein_g: protein,
        carbs_g: carbs,
        fat_g: fat,
        source: "video",
      };
      if (Array.isArray(d.food_groups) && d.food_groups.length) payload.food_groups = d.food_groups;
      videoSaveBtn.disabled = true;
      const saved = await postMeal(payload);
      setStatus(
        videoStatus,
        tr("已记入{meal}：{dish}。", { meal: mealLabel(saved.meal_type), dish: saved.dish_name }),
        "success",
      );
      videoSaveBtn.textContent = tr("已保存");
    } catch (error) {
      videoSaveBtn.disabled = false;
      setStatus(videoStatus, error.message || tr("保存失败，请稍后再试。"), "error");
    }
  });

  // ---------------- 餐盘照片记一餐 ----------------
  let photoData = null;
  const mealPhotoBtn = $("mealPhotoBtn");
  const mealPhotoStatus = $("mealPhotoStatus");
  const mealPhotoResult = $("mealPhotoResult");
  const mealPhotoSaveBtn = $("mealPhotoSaveBtn");

  mealPhotoBtn.addEventListener("click", async () => {
    if (!requireConsent(mealPhotoStatus)) return;
    const file = fileFrom($("mealPhoto"));
    if (!file) { setStatus(mealPhotoStatus, tr("请先选择一张餐盘照片。"), "error"); return; }
    const fd = new FormData();
    fd.append("photo", file);
    fd.append("meal_type", $("mealPhotoType").value);
    mealPhotoBtn.disabled = true;
    mealPhotoResult.hidden = true;
    setStatus(mealPhotoStatus, tr("正在识别和估算…"), "");
    try {
      const data = await requestJson("/api/vision/meal-photo", { method: "POST", body: fd });
      if (!data.recognized) {
        photoData = null;
        setStatus(mealPhotoStatus, tr(data.notice || "没认出食物，请重拍或手动输入。"), "error");
        return;
      }
      photoData = data;
      $("mealPhotoTitle").textContent = tr("{dish}{portion}", {
        dish: data.dish_name,
        portion: data.portion ? " · " + data.portion : "",
      });
      renderNumbers($("mealPhotoNumbers"), [
        [tr("热量 kcal"), fmt(data.calories_kcal, 0)],
        [tr("蛋白质 g"), fmt(data.protein_g, 1)],
        [tr("碳水 g"), fmt(data.carbs_g, 1)],
        [tr("脂肪 g"), fmt(data.fat_g, 1)],
        [tr("纤维 g"), fmt(data.fiber_g, 1)],
        [tr("钠 mg"), fmt(data.sodium_mg, 1)],
        [tr("GI 估算"), data.gi_value === null || data.gi_value === undefined ? "—" : String(data.gi_value)],
      ]);
      renderRisks($("mealPhotoRisks"), data.risk_flags || []);
      $("mealPhotoEditName").value = textValue("mealPhotoEditName", data.dish_name);
      setSelect("mealPhotoEditMealType", $("mealPhotoType").value);
      $("mealPhotoEditServings").value = "1";
      $("mealPhotoEditCalories").value = textValue("mealPhotoEditCalories", data.calories_kcal);
      $("mealPhotoEditProtein").value = textValue("mealPhotoEditProtein", data.protein_g);
      $("mealPhotoEditCarbs").value = textValue("mealPhotoEditCarbs", data.carbs_g);
      $("mealPhotoEditFat").value = textValue("mealPhotoEditFat", data.fat_g);
      $("mealPhotoEditSodium").value = textValue("mealPhotoEditSodium", data.sodium_mg);
      $("mealPhotoEditAddedSugar").value = textValue("mealPhotoEditAddedSugar", data.added_sugar_g);
      mealPhotoSaveBtn.disabled = false;
      mealPhotoSaveBtn.textContent = tr("保存到饮食记录");
      mealPhotoResult.hidden = false;
      setStatus(
        mealPhotoStatus,
        tr(data.notice || "识别完成；保存前可核对/修改菜名、餐次、份量和营养值。"),
        "success",
      );
    } catch (error) {
      setStatus(mealPhotoStatus, error.message || tr("识别失败，请稍后再试。"), "error");
    } finally {
      mealPhotoBtn.disabled = false;
    }
  });

  mealPhotoSaveBtn.addEventListener("click", async () => {
    if (!photoData) return;
    const d = photoData;
    try {
      const dish_name = readText("mealPhotoEditName", "菜名", 80);
      const meal_type = $("mealPhotoEditMealType").value;
      const servings = readNumber("mealPhotoEditServings", "份量（份）", { min: 0.1, max: 20 });
      const calories = readNumber("mealPhotoEditCalories", "热量（kcal）", { min: 0, max: 5000 });
      const protein = readNumber("mealPhotoEditProtein", "蛋白质（g）", { min: 0, max: 500 });
      const carbs = readNumber("mealPhotoEditCarbs", "碳水（g）", { min: 0, max: 1000 });
      const fat = readNumber("mealPhotoEditFat", "脂肪（g）", { min: 0, max: 1000 });
      const sodium = readNumber("mealPhotoEditSodium", "钠（mg）", { min: 0, max: 20000, required: false });
      const addedSugar = readNumber("mealPhotoEditAddedSugar", "添加糖（g）", { min: 0, max: 1000, required: false });
      mealPhotoSaveBtn.disabled = true;
      const saved = await postMeal({
        dish_name,
        meal_type,
        servings,
        calories_kcal: Math.round(calories),
        protein_g: protein,
        carbs_g: carbs,
        fat_g: fat,
        fiber_g: Number(d.fiber_g) || 0,
        added_sugar_g: addedSugar === null ? 0 : addedSugar,
        sodium_mg: sodium === null ? 0 : sodium,
        gi_value: d.gi_value === null || d.gi_value === undefined ? null : Number(d.gi_value),
        purine_level: d.purine_level || null,
        food_groups: d.food_groups || [],
        source: "photo",
      });
      setStatus(
        mealPhotoStatus,
        tr("已记入{meal}：{dish}。", { meal: mealLabel(saved.meal_type), dish: saved.dish_name }),
        "success",
      );
      mealPhotoSaveBtn.textContent = tr("已保存");
    } catch (error) {
      mealPhotoSaveBtn.disabled = false;
      setStatus(mealPhotoStatus, error.message || tr("保存失败，请稍后再试。"), "error");
    }
  });
})();
