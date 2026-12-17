(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const TOKEN_KEY = "fridgechef_token";
  const token = localStorage.getItem(TOKEN_KEY) || "";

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
  const fitnessGoalsPanel = $("fitnessGoalsPanel");
  const primaryGoal = $("primaryGoal");
  const directionInputs = form.querySelectorAll('input[name="direction"]');
  const fitnessGoalInputs = form.querySelectorAll('input[name="fitness_goals"]');

  const GOAL_LABELS = {
    gain_muscle: "增肌",
    gain_weight: "增重",
    lose_fat: "减脂",
    lose_weight: "减肥",
    body_recomp: "塑形",
  };

  const fields = {
    sex: $("sex"),
    age: $("age"),
    height_cm: $("height_cm"),
    weight_kg: $("weight_kg"),
    activity_level: $("activity_level"),
    target_weight_kg: $("target_weight_kg"),
  };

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

  function getDirection() {
    const checked = form.querySelector('input[name="direction"]:checked');
    return checked ? checked.value : "healthy";
  }

  function getCheckedGoals() {
    return Array.from(form.querySelectorAll('input[name="fitness_goals"]:checked'))
      .map((input) => input.value);
  }

  function refreshPrimaryOptions(preferred) {
    const goals = getCheckedGoals();
    const previous = preferred ?? primaryGoal.value;
    primaryGoal.textContent = "";
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = goals.length ? "请选择主目标" : "先勾选一个健身目标";
    primaryGoal.appendChild(placeholder);
    for (const goal of goals) {
      const option = document.createElement("option");
      option.value = goal;
      option.textContent = GOAL_LABELS[goal] || goal;
      primaryGoal.appendChild(option);
    }
    if (goals.length === 1) primaryGoal.value = goals[0];
    else if (goals.includes(previous)) primaryGoal.value = previous;
    else primaryGoal.value = "";
    primaryGoal.disabled = getDirection() !== "fitness" || goals.length === 0;
  }

  function updateDirectionUi(preferred) {
    fitnessGoalsPanel.hidden = getDirection() !== "fitness";
    refreshPrimaryOptions(preferred);
  }

  function fillProfile(profile) {
    form.reset();
    fitnessGoalInputs.forEach((input) => {
      input.checked = false;
    });
    if (!profile) {
      const healthy = form.querySelector('input[name="direction"][value="healthy"]');
      if (healthy) healthy.checked = true;
      updateDirectionUi("");
      return;
    }

    fields.sex.value = profile.sex || "";
    fields.age.value = profile.age ?? "";
    fields.height_cm.value = profile.height_cm ?? "";
    fields.weight_kg.value = profile.weight_kg ?? "";
    fields.activity_level.value = profile.activity_level || "";
    fields.target_weight_kg.value = profile.target_weight_kg ?? "";

    const goals = profile.fitness_goals || [];
    const direction = profile.direction || (goals.length ? "fitness" : "healthy");
    const directionInput = form.querySelector(
      'input[name="direction"][value="' + direction + '"]'
    );
    if (directionInput) directionInput.checked = true;
    fitnessGoalInputs.forEach((input) => {
      input.checked = goals.includes(input.value);
    });
    updateDirectionUi(profile.goal || "");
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
    if (getDirection() === "healthy" && mode === "maintain") label = "健康饮食";

    $("targetMode").textContent =
      adjust > 0
        ? label + "：在 TDEE 上加 " + adjust + " kcal"
        : adjust < 0
          ? label + "：在 TDEE 上减 " + Math.abs(adjust) + " kcal"
          : label + "：按 TDEE 吃";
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
  }

  async function loadProfile() {
    setLoading();
    if (!token) {
      showError("请先登录，再填写健身档案。可以返回聊天页登录。");
      return;
    }
    try {
      const response = await fetch("/api/profile", {
        headers: { Authorization: "Bearer " + token },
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
    const direction = getDirection();
    const targetWeightRaw = fields.target_weight_kg.value.trim();
    const goals = direction === "fitness" ? getCheckedGoals() : [];
    return {
      sex: fields.sex.value,
      age: Number(fields.age.value),
      height_cm: Number(fields.height_cm.value),
      weight_kg: Number(fields.weight_kg.value),
      activity_level: fields.activity_level.value,
      goal: direction === "fitness" ? primaryGoal.value : "maintain",
      fitness_goals: goals,
      target_weight_kg: targetWeightRaw ? Number(targetWeightRaw) : null,
    };
  }

  async function saveProfile(event) {
    event.preventDefault();
    setSaveStatus("", false);
    const payload = readPayload();
    if (getDirection() === "fitness" && payload.fitness_goals.length === 0) {
      setSaveStatus("先勾选至少一个健身目标。", true);
      return;
    }
    if (getDirection() === "fitness" && !payload.goal) {
      setSaveStatus("多选以后，再挑一个主目标。", true);
      primaryGoal.focus();
      return;
    }
    saveBtn.disabled = true;
    const originalLabel = saveBtn.textContent;
    saveBtn.textContent = "正在保存…";
    try {
      const response = await fetch("/api/profile", {
        method: "PUT",
        headers: {
          Authorization: "Bearer " + token,
          "Content-Type": "application/json",
        },
        body: JSON.stringify(payload),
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

  directionInputs.forEach((input) => {
    input.addEventListener("change", () => updateDirectionUi());
  });
  fitnessGoalInputs.forEach((input) => {
    input.addEventListener("change", () => refreshPrimaryOptions());
  });

  form.addEventListener("submit", saveProfile);
  retryBtn.addEventListener("click", loadProfile);
  loadProfile();
})();
