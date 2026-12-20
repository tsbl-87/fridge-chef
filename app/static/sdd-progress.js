(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const dateInput = () => {
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
  };
  const MEAL_LABELS = { breakfast: "早餐", lunch: "午餐", dinner: "晚餐", snack: "加餐" };
  let dayType = "";

  async function errorText(response) {
    let data = null;
    try { data = await response.json(); } catch (_error) { /* ignore */ }
    if (data && typeof data.detail === "string") return data.detail;
    return "操作没有成功，请稍后再试。";
  }
  async function api(path, options = {}) {
    let response;
    try { response = await fetch(path, options); } catch (_error) { throw new Error("网络开小差了，请稍后再试。"); }
    if (response.status === 401) throw new Error("请先登录。");
    if (response.status === 204) return null;
    if (!response.ok) throw new Error(await errorText(response));
    return response.json();
  }
  function fmt(value, digits = 1) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
    return Number(value).toFixed(digits).replace(/\.0$/, "");
  }
  function numberCard(label, value) {
    const card = document.createElement("div");
    card.className = "sdd-number";
    const strong = document.createElement("strong");
    strong.textContent = value;
    const span = document.createElement("span");
    span.textContent = label;
    card.append(strong, span);
    return card;
  }
  function bucketText(bucket) {
    if (!bucket) return "—";
    if (bucket.target === null || bucket.target === undefined) return fmt(bucket.consumed) + "（无目标）";
    return fmt(bucket.consumed) + " / " + fmt(bucket.target);
  }
  function renderProgress(data) {
    const box = $("sddMacros");
    box.textContent = "";
    box.append(
      numberCard("碳水 g（已摄入 / 目标）", bucketText(data.carbs_g)),
      numberCard("脂肪 g（已摄入 / 目标）", bucketText(data.fat_g)),
      numberCard("膳食纤维 g（已摄入 / 目标）", bucketText(data.fiber_g)),
      numberCard("运动消耗 kcal", fmt(data.burned_kcal || 0)),
    );
    if (data.burned_kcal > 0) {
      box.append(numberCard("含运动的蛋白质额度 g", bucketText(data.adjusted_protein_g)));
    }
    const warningBox = $("sddWarnings");
    warningBox.textContent = "";
    for (const flag of data.warnings || []) {
      const item = document.createElement("div");
      item.className = "sdd-risk";
      item.dataset.level = flag.level || "warning";
      const strong = document.createElement("strong");
      strong.textContent = flag.title || "饮食提醒";
      item.append(strong, document.createTextNode(flag.message || ""));
      warningBox.appendChild(item);
    }
    if (!(data.warnings || []).length) {
      const hint = document.createElement("p");
      hint.className = "field-hint";
      hint.textContent = "今天没有慢病上限提醒。";
      warningBox.appendChild(hint);
    }
    const balance = data.balance || {};
    $("sddBalance").textContent = "今日均衡度：" + (balance.score === undefined ? "—" : balance.score + " 分") + "。" + (balance.message || "");
    $("sddProgressStatus").textContent = data.day_type_label ? "当前按「" + data.day_type_label + "」标准显示。" : "当前按基础目标显示。";
  }

  async function renderWorkouts() {
    const list = $("workoutList");
    list.textContent = "";
    try {
      const data = await api("/api/fitness/workouts?date=" + encodeURIComponent(dateInput()));
      for (const item of data.workouts || []) {
        const li = document.createElement("li");
        const text = document.createElement("span");
        text.textContent = item.exercise_name + " · " + fmt(item.duration_minutes) + " 分钟 · " + fmt(item.calories_burned) + " kcal（" + item.intensity + "）";
        const del = document.createElement("button");
        del.type = "button";
        del.className = "ghost-button";
        del.textContent = "删除";
        del.addEventListener("click", async () => {
          del.disabled = true;
          try {
            await api("/api/fitness/workouts/" + encodeURIComponent(item.id), { method: "DELETE" });
            await reload();
          } catch (error) {
            $("workoutStatus").textContent = error.message || "删除失败。";
            del.disabled = false;
          }
        });
        li.append(text, document.createTextNode(" "), del);
        list.appendChild(li);
      }
      if (!(data.workouts || []).length) {
        const li = document.createElement("li");
        li.textContent = "今天还没有运动消耗记录。";
        list.appendChild(li);
      }
      if (data.total_burned_kcal > 0) {
        const li = document.createElement("li");
        li.textContent = "今日运动合计 " + fmt(data.total_burned_kcal) + " kcal，蛋白质额度约 +" + fmt(data.protein_target_bonus_g) + " g。";
        list.appendChild(li);
      }
    } catch (error) {
      $("workoutStatus").textContent = error.message || "运动记录加载失败。";
    }
  }

  async function reload() {
    try {
      let url = "/api/fitness/progress?date=" + encodeURIComponent(dateInput());
      if (dayType) url += "&day_type=" + encodeURIComponent(dayType);
      const data = await api(url);
      renderProgress(data);
      await renderWorkouts();
    } catch (error) {
      $("sddProgressStatus").textContent = error.message || "更细的今日数据加载失败。";
    }
  }

  document.querySelectorAll("[data-day-type]").forEach((button) => {
    button.addEventListener("click", async () => {
      dayType = button.dataset.dayType === "rest" ? "" : button.dataset.dayType;
      await reload();
    });
  });

  $("workoutSubmit").addEventListener("click", async () => {
    const name = $("workoutName").value.trim();
    const minutes = Number($("workoutMinutes").value);
    const calRaw = $("workoutCalories").value.trim();
    if (!name) { $("workoutStatus").textContent = "请填写运动名称。"; return; }
    if (!(minutes > 0) && !calRaw) { $("workoutStatus").textContent = "请填写时长，或者直接填消耗千卡。"; return; }
    $("workoutSubmit").disabled = true;
    $("workoutStatus").textContent = "正在记录…";
    try {
      const payload = {
        exercise_name: name,
        duration_minutes: Number.isFinite(minutes) ? minutes : 0,
        intensity: $("workoutIntensity").value,
      };
      if (calRaw) payload.calories_burned = Number(calRaw);
      const saved = await api("/api/fitness/workouts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      $("workoutStatus").textContent = "已记录：" + saved.exercise_name + " " + fmt(saved.calories_burned) + " kcal；今日热量与蛋白质额度已上调（估算）。";
      await reload();
    } catch (error) {
      $("workoutStatus").textContent = error.message || "记录失败，请稍后再试。";
    } finally {
      $("workoutSubmit").disabled = false;
    }
  });

  function planMealList(meals) {
    const list = document.createElement("ul");
    list.className = "sdd-list";
    for (const meal of meals || []) {
      const li = document.createElement("li");
      const serving = meal.recipe_servings !== undefined ? " × " + fmt(meal.recipe_servings) + " 份" : "";
      let text = (meal.slot_label || "") + "：" + (meal.title || "") + serving + "，" + fmt(meal.calories_kcal, 0) + " kcal / 蛋白 " + fmt(meal.protein_g) + " g";
      if (meal.carbs_g !== null && meal.carbs_g !== undefined) text += " / 碳水 " + fmt(meal.carbs_g) + " g";
      if (meal.estimated_gi !== null && meal.estimated_gi !== undefined) text += " / GI " + fmt(meal.estimated_gi, 0);
      if (meal.estimated_gl !== null && meal.estimated_gl !== undefined) text += " / GL " + fmt(meal.estimated_gl);
      li.textContent = text + (meal.reason ? "。理由：" + meal.reason : "");
      if (meal.chronic_flags && meal.chronic_flags.length) {
        const warn = document.createElement("span");
        warn.className = "sdd-risk";
        warn.dataset.level = "warning";
        warn.textContent = "慢病提醒：" + meal.chronic_flags.map((flag) => flag.title || flag.code).join("；");
        li.appendChild(document.createElement("br"));
        li.appendChild(warn);
      }
      list.appendChild(li);
    }
    return list;
  }

  function renderMealPlan(data) {
    const box = $("mealPlanResult");
    box.textContent = "";
    if (data.scope === "week") {
      for (const day of data.days || []) {
        const heading = document.createElement("h3");
        heading.textContent = day.date + " · " + day.day_type_label + " · 合计 " + fmt(day.totals.calories_kcal, 0) + " kcal / 蛋白 " + fmt(day.totals.protein_g) + " g";
        box.append(heading, planMealList(day.meals));
      }
      return;
    }
    const heading = document.createElement("h3");
    heading.textContent = (data.day_type_label || data.goal_label || "餐单") + " · 合计 " + fmt(data.totals.calories_kcal, 0) + " kcal / 蛋白 " + fmt(data.totals.protein_g) + " g";
    box.append(heading, planMealList(data.meals));
  }

  async function loadMealPlan(scope, dayType) {
    $("mealPlanStatus").textContent = "正在生成餐单…";
    let url = "/api/fitness/meal-plan?scope=" + encodeURIComponent(scope);
    if (dayType) url += "&day_type=" + encodeURIComponent(dayType);
    try {
      const data = await api(url);
      renderMealPlan(data);
      $("mealPlanStatus").textContent = data.scope === "week" ? "已生成 7 天参考食谱。" : "已生成" + (data.day_type_label || "餐单") + "。营养为估算，请按实际情况确认。";
    } catch (error) {
      $("mealPlanResult").textContent = "";
      $("mealPlanStatus").textContent = error.message || "暂时无法生成餐单，请先完善身体档案。";
    }
  }
  $("planRestBtn").addEventListener("click", () => loadMealPlan("day", "rest"));
  $("planTrainingBtn").addEventListener("click", () => loadMealPlan("day", "training"));
  $("planWeekBtn").addEventListener("click", () => loadMealPlan("week", null));
  reload();
})();
