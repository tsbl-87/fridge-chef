(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const loadingBox = $("profileLoading");
  const errorBox = $("profileError");
  const errorText = $("profileErrorText");
  const retryBtn = $("retryBtn");
  const page = $("profilePage");
  const form = $("profileForm");
  const saveBtn = $("saveBtn");
  const saveStatus = $("saveStatus");
  const targetsEmpty = $("targetsEmpty");
  const targetsCard = $("targetsCard");
  const goalSummary = $("goalSummary");
  const goalSummaryDetail = $("goalSummaryDetail");
  const sceneSummary = $("sceneSummary");

  const GOAL_LABELS = {
    gain_muscle: "增肌",
    gain_weight: "增重",
    lose_fat: "减脂",
    lose_weight: "减肥",
    body_recomp: "塑形",
    maintain: "保持",
  };

  const fields = {
    sex: $("sex"),
    age: $("age"),
    height_cm: $("height_cm"),
    weight_kg: $("weight_kg"),
    activity_level: $("activity_level"),
    target_weight_kg: $("target_weight_kg"),
    training_days_per_week: $("training_days_per_week"),
    allergens: $("allergens"),
    dietaryRestrictions: $("dietary_restrictions"),
    medicalNotes: $("medical_notes"),
  };

  let currentDirection = "healthy";

  function readError(data, fallback) {
    if (!data) return fallback;
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) {
      return data.detail.map((item) => item.msg || String(item)).join("；");
    }
    if (typeof data.message === "string") return data.message;
    return fallback;
  }

  function setLoading() {
    errorBox.hidden = true;
    page.hidden = true;
    loadingBox.hidden = false;
  }

  function showError(message) {
    loadingBox.hidden = true;
    page.hidden = true;
    errorText.textContent = message;
    errorBox.hidden = false;
  }

  function setSaveStatus(message, isError) {
    saveStatus.textContent = message || "";
    saveStatus.classList.toggle("is-error", Boolean(isError));
  }

  function formatNumber(value) {
    const number = Number(value);
    if (!Number.isFinite(number)) return "";
    return number.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
  }

  function goalLabel(value) {
    return GOAL_LABELS[value] || value || "保持";
  }

  function sceneLabel(value) {
    if (value === "home") return "居家健身";
    if (value === "gym") return "健身房健身";
    return "";
  }

  function renderSceneSummary(profile) {
    const label = sceneLabel(profile && profile.fitness_scene);
    sceneSummary.textContent = label
      ? "运动场景：" + label + "。想换场景，在聊天里回复【居家健身】或【健身房健身】。"
      : "运动场景：还没选择。在聊天里回复【居家健身】或【健身房健身】，我会记住并按场景推荐。";
  }

  function renderGoalSummary(profile) {
    renderSceneSummary(profile);
    if (!profile) {
      goalSummary.textContent = "还没设置";
      goalSummaryDetail.textContent = "在聊天里点「选健身目标」，可以选健身、普通或医疗健康；健身可多选目标。";
      return;
    }
    const goals = profile.fitness_goals || [];
    if (profile.direction === "medical") {
      goalSummary.textContent = "医疗健康";
      goalSummaryDetail.textContent = "不设健身目标，不诊断、不开药，不能替代医生。要改方向，去聊天里说「选健身目标」。";
      return;
    }
    if (profile.direction === "fitness" || goals.length) {
      goalSummary.textContent = "健身：" + goals.map(goalLabel).join("、");
      goalSummaryDetail.textContent =
        "主目标：" + goalLabel(profile.goal) + "，每日热量按主目标算。要改就去聊天里说「选健身目标」。";
    } else {
      goalSummary.textContent = "普通：按维持热量吃";
      goalSummaryDetail.textContent = "不设健身目标。要换成健身或改目标，去聊天里说「选健身目标」。";
    }
  }

  function fillProfile(profile) {
    form.reset();
    if (!profile) {
      currentDirection = "healthy";
      renderGoalSummary(null);
      return;
    }
    fields.sex.value = profile.sex || "";
    fields.age.value = profile.age ?? "";
    fields.height_cm.value = profile.height_cm ?? "";
    fields.weight_kg.value = profile.weight_kg ?? "";
    fields.activity_level.value = profile.activity_level || "";
    fields.target_weight_kg.value = profile.target_weight_kg ?? "";
    fields.training_days_per_week.value = profile.training_days_per_week ?? "";
    fields.allergens.value = (profile.allergens || []).join("、");
    fields.dietaryRestrictions.value = (profile.dietary_restrictions || []).join("、");
    fields.medicalNotes.value = profile.medical_notes || "";
    const tastes = new Set(profile.taste_prefs || []);
    for (const box of document.querySelectorAll('input[name="taste_prefs"]')) {
      box.checked = tastes.has(box.value);
    }
    currentDirection = profile.direction
      || ((profile.fitness_goals || []).length ? "fitness" : "healthy");
    renderGoalSummary(profile);
  }

  function renderTargets(targets) {
    if (!targets) {
      targetsCard.hidden = true;
      targetsEmpty.hidden = false;
      return;
    }
    const mode = targets.mode || "maintain";
    const adjust = Number(targets.mode_adjust_kcal) || 0;
    const tdee = Number(targets.tdee) || 0;
    const calorie = Number(targets.calorie_target_kcal) || 0;
    let label = targets.mode_label || mode;
    if (currentDirection === "healthy" && mode === "maintain") label = "普通";

    if (currentDirection === "medical" && mode === "maintain") {
      $("targetMode").textContent = "医疗健康：按 TDEE 估算";
    } else {
      $("targetMode").textContent =
        adjust > 0
          ? label + "：在 TDEE 上加 " + adjust + " kcal"
          : adjust < 0
            ? label + "：在 TDEE 上减 " + Math.abs(adjust) + " kcal"
            : label + "：按 TDEE 吃";
    }
    $("calorieTarget").textContent = formatNumber(calorie);
    $("bmrValue").textContent = formatNumber(targets.bmr) + " kcal";
    $("tdeeValue").textContent = formatNumber(tdee) + " kcal";
    $("proteinValue").textContent = formatNumber(targets.protein_target_g) + " g / 天";

    const rawTarget = Math.round(tdee + adjust);
    if (targets.adjusted_to_safety_floor) {
      $("targetRule").textContent =
        "公式算出 " + formatNumber(rawTarget) + " kcal，低于安全下限，按 " + formatNumber(calorie) + " kcal 计算。";
    } else if (adjust > 0) {
      $("targetRule").textContent =
        "TDEE " + formatNumber(tdee) + " + " + adjust + " = " + formatNumber(tdee + adjust) + "，取整 " + formatNumber(calorie) + " kcal。";
    } else if (adjust < 0) {
      $("targetRule").textContent =
        "TDEE " + formatNumber(tdee) + " − " + Math.abs(adjust) + " = " + formatNumber(tdee + adjust) + "，取整 " + formatNumber(calorie) + " kcal。";
    } else {
      $("targetRule").textContent = "按 TDEE " + formatNumber(tdee) + " 取整，目标 " + formatNumber(calorie) + " kcal。";
    }

    const notes = $("targetNotes");
    notes.textContent = "";
    for (const note of targets.notes || []) {
      const li = document.createElement("li");
      li.textContent = note;
      notes.appendChild(li);
    }
    targetsEmpty.hidden = true;
    targetsCard.hidden = false;
  }

  function applyResponse(data) {
    fillProfile(data.profile);
    renderTargets(data.targets);
    const note = $("defaultProfileNote");
    if (note) note.hidden = !data.initial;
  }

  async function loadProfile() {
    setLoading();
    try {
      const response = await fetch("/api/profile", {
      });
      if (response.status === 401) {
        showError("登录已过期，请返回聊天页重新登录。");
        return;
      }
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        showError(readError(data, "健身档案加载失败，请稍后重试。"));
        return;
      }
      const data = await response.json();
      applyResponse(data);
      loadingBox.hidden = true;
      page.hidden = false;
    } catch (_error) {
      showError("网络开小差了，健身档案没加载出来。可以点重新加载再试。");
    }
  }

  function readPayload() {
    const targetWeightRaw = fields.target_weight_kg.value.trim();
    const splitList = (value) => Array.from(new Set(
      String(value || "").split(/[,，、;；\n]+/).map((item) => item.trim()).filter(Boolean)
    ));
    return {
      sex: fields.sex.value,
      age: Number(fields.age.value),
      height_cm: Number(fields.height_cm.value),
      weight_kg: Number(fields.weight_kg.value),
      activity_level: fields.activity_level.value,
      target_weight_kg: targetWeightRaw ? Number(targetWeightRaw) : null,
      training_days_per_week: fields.training_days_per_week && fields.training_days_per_week.value.trim()
        ? Number(fields.training_days_per_week.value) : null,
      allergens: splitList(fields.allergens.value),
      dietary_restrictions: splitList(fields.dietaryRestrictions.value),
      medical_notes: fields.medicalNotes.value.trim() || null,
      taste_prefs: Array.from(document.querySelectorAll('input[name="taste_prefs"]:checked'))
        .map((box) => box.value),
    };
  }

  async function saveProfile(event) {
    event.preventDefault();
    setSaveStatus("", false);
    saveBtn.disabled = true;
    const originalLabel = saveBtn.textContent;
    saveBtn.textContent = "正在保存…";
    try {
      const response = await fetch("/api/profile", {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(readPayload()),
      });
      if (response.status === 401) {
        showError("登录已过期，请返回聊天页重新登录。");
        return;
      }
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(readError(data, "保存失败，请检查填写内容。"));
      }
      applyResponse(data);
      setSaveStatus("已保存，目标已更新。", false);
    } catch (error) {
      setSaveStatus(error.message || "保存失败，请稍后再试。", true);
    } finally {
      saveBtn.disabled = false;
      saveBtn.textContent = originalLabel;
    }
  }

  form.addEventListener("submit", saveProfile);
  retryBtn.addEventListener("click", loadProfile);
  loadProfile();
})();
