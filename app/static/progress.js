(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const loadingBox = $("progressLoading");
  const errorBox = $("progressError");
  const errorText = $("progressErrorText");
  const retryBtn = $("retryBtn");
  const page = $("progressPage");
  const progressDate = $("progressDate");
  const progressSummary = $("progressSummary");
  const targetMissing = $("targetMissing");
  const recommendBtn = $("recommendBtn");
  const cravingToggle = $("cravingToggle");
  const recommendHint = $("recommendHint");
  const recommendStatus = $("recommendStatus");
  const recommendEmpty = $("recommendEmpty");
  const recommendList = $("recommendList");
  const mealForm = $("mealForm");
  const recipeSelect = $("recipeSelect");
  const mealType = $("mealType");
  const servings = $("servings");
  const mealPreview = $("mealPreview");
  const mealSubmit = $("mealSubmit");
  const mealStatus = $("mealStatus");
  const mealEmpty = $("mealEmpty");
  const mealList = $("mealList");
  const mealCount = $("mealCount");
  const weightForm = $("weightForm");
  const weightInput = $("weightInput");
  const weightSubmit = $("weightSubmit");
  const weightStatus = $("weightStatus");
  const latestWeight = $("latestWeight");
  const weightChange = $("weightChange");
  const weightTarget = $("weightTarget");
  const weightTrendBadge = $("weightTrendBadge");
  const weightEmpty = $("weightEmpty");
  const weightChartWrap = $("weightChartWrap");
  const weightChart = $("weightChart");
  const weightChartDesc = $("weightChartDesc");
  const weightChartGrid = $("weightChartGrid");
  const weightChartLine = $("weightChartLine");
  const weightChartPoints = $("weightChartPoints");
  const weightChartLabels = $("weightChartLabels");
  const weightHistory = $("weightHistory");
  const weightHistoryEmpty = $("weightHistoryEmpty");
  const reminderCard = $("reminderCard");
  const reminderDueWrap = $("reminderDueWrap");
  const reminderDueList = $("reminderDueList");
  const reminderExpiringWrap = $("reminderExpiringWrap");
  const reminderExpiringList = $("reminderExpiringList");
  const reminderStatus = $("reminderStatus");

  const MEAL_LABELS = {
    breakfast: "早餐",
    lunch: "午餐",
    dinner: "晚餐",
    snack: "加餐",
  };
  const TREND_LABELS = {
    down: "下降",
    up: "上升",
    stable: "持平",
  };
  const SVG_NS = "http://www.w3.org/2000/svg";

  const state = {
    recipes: [],
    day: null,
    meals: [],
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

  function formatNumber(value, digits = 2) {
    const number = Number(value);
    if (!Number.isFinite(number)) return "0";
    return number.toLocaleString("zh-CN", {
      useGrouping: false,
      minimumFractionDigits: 0,
      maximumFractionDigits: digits,
    });
  }

  function formatSignedChange(value) {
    if (value === null || value === undefined) return "";
    const number = Number(value);
    if (!Number.isFinite(number)) return "";
    if (Math.abs(number) < 0.005) return "0";
    const sign = number < 0 ? "−" : "+";
    return sign + formatNumber(Math.abs(number));
  }

  function localDateString() {
    const now = new Date();
    const month = String(now.getMonth() + 1).padStart(2, "0");
    const day = String(now.getDate()).padStart(2, "0");
    return now.getFullYear() + "-" + month + "-" + day;
  }

  function formatLongDate(iso) {
    const parts = String(iso || "").split("-").map(Number);
    if (parts.length !== 3 || parts.some((part) => !Number.isFinite(part))) return "";
    const value = new Date(parts[0], parts[1] - 1, parts[2]);
    const weekday = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"][value.getDay()];
    return parts[0] + "年" + parts[1] + "月" + parts[2] + "日 · " + weekday;
  }

  function formatTime(value) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
  }

  function formatRecordDate(value) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return (date.getMonth() + 1) + "月" + date.getDate() + "日";
  }

  function formatShortDay(iso) {
    const text = String(iso || "");
    return text.length >= 10 ? text.slice(5) : text;
  }

  function setStatus(element, message, kind) {
    element.textContent = message || "";
    element.classList.toggle("is-error", kind === "error");
    element.classList.toggle("is-success", kind === "success");
  }

  function showPage() {
    errorBox.hidden = true;
    loadingBox.hidden = true;
    page.hidden = false;
  }

  function showError(message) {
    loadingBox.hidden = true;
    page.hidden = true;
    errorText.textContent = message;
    errorBox.hidden = false;
  }

  async function api(path, options = {}) {
    const headers = new Headers(options.headers || {});
    if (options.body) headers.set("Content-Type", "application/json");
    let response;
    try {
      response = await fetch(path, { ...options, headers });
    } catch (_error) {
      throw new Error("网络开小差了，稍后再试。");
    }
    if (response.status === 401) {
      throw new Error("请先登录或确认登录是否已过期，请返回聊天页重新登录。");
    }
    if (response.status === 204) return null;
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      throw new Error(readError(data, "操作没有成功，请稍后再试。"));
    }
    return data;
  }

  function renderProgress(data) {
    const calories = data.calories;
    const protein = data.protein_g;
    const hasCalorieTarget = calories.target !== null && calories.target !== undefined;
    const hasProteinTarget = protein.target !== null && protein.target !== undefined;
    const hasTargets = hasCalorieTarget && hasProteinTarget;

    progressDate.textContent = formatLongDate(data.date);
    targetMissing.hidden = hasTargets;
    recommendHint.textContent = hasTargets
      ? "按你的健身目标和冰箱里的食材，先看 3 道菜。"
      : "还缺健身档案。点「按目标推荐」会提示先补全档案。";

    if (!hasTargets) {
      progressSummary.textContent =
        "今日已摄入 " + formatNumber(calories.consumed) + " kcal，蛋白质 " +
        formatNumber(protein.consumed) + " g。还没有完整的每日目标。";
    } else {
      let summary =
        "已摄入 " + formatNumber(calories.consumed) + " / " +
        formatNumber(calories.target) + " kcal，" +
        formatNumber(protein.consumed) + " / " + formatNumber(protein.target) + " g";
      if (calories.remaining >= 0 && protein.remaining >= 0) {
        summary += "，剩余 " + formatNumber(calories.remaining) + " kcal，" +
          formatNumber(protein.remaining) + " g";
      } else {
        summary += calories.remaining >= 0
          ? "，剩余 " + formatNumber(calories.remaining) + " kcal"
          : "，已超出 " + formatNumber(Math.abs(calories.remaining)) + " kcal";
        summary += protein.remaining >= 0
          ? "，剩余 " + formatNumber(protein.remaining) + " g"
          : "，蛋白质已超出 " + formatNumber(Math.abs(protein.remaining)) + " g";
      }
      progressSummary.textContent = summary + "。";
    }

    const metrics = $("progressMetrics");
    if (metrics) {
      const remaining = (value, unit) => value >= 0
        ? formatNumber(value) + " " + unit
        : "已超出 " + formatNumber(Math.abs(value)) + " " + unit;
      const items = [
        ["已摄入热量", formatNumber(calories.consumed) + " kcal",
          hasCalorieTarget ? "目标 " + formatNumber(calories.target) + " kcal" : "还没有目标"],
        ["还可摄入热量", hasCalorieTarget ? remaining(calories.remaining, "kcal") : "—",
          hasCalorieTarget ? "剩余额度" : "先补健身档案"],
        ["已摄入蛋白质", formatNumber(protein.consumed) + " g",
          hasProteinTarget ? "目标 " + formatNumber(protein.target) + " g" : "还没有目标"],
        ["还可摄入蛋白质", hasProteinTarget ? remaining(protein.remaining, "g") : "—",
          hasProteinTarget ? "剩余额度" : "先补健身档案"],
      ];
      metrics.replaceChildren();
      for (const [label, value, note] of items) {
        const card = document.createElement("div");
        card.className = "progress-metric";
        const name = document.createElement("span");
        name.className = "progress-metric-label";
        name.textContent = label;
        const number = document.createElement("strong");
        number.className = "progress-metric-value";
        number.textContent = value;
        const hint = document.createElement("span");
        hint.className = "progress-metric-note";
        hint.textContent = note;
        card.append(name, number, hint);
        metrics.appendChild(card);
      }
    }

    setMeter({
      value: calories.consumed,
      target: calories.target,
      bar: $("calorieProgress"),
      percent: $("caloriePercent"),
      detail: $("calorieDetail"),
      unit: "kcal",
      label: "热量",
    });
    setMeter({
      value: protein.consumed,
      target: protein.target,
      bar: $("proteinProgress"),
      percent: $("proteinPercent"),
      detail: $("proteinDetail"),
      unit: "g",
      label: "蛋白质",
    });
  }

  function setMeter({ value, target, bar, percent, detail, unit, label }) {
    const meter = bar.closest(".progress-meter");
    if (target === null || target === undefined) {
      bar.max = 1;
      bar.value = 0;
      bar.setAttribute("aria-valuetext", "还没有目标");
      percent.textContent = "还没有目标";
      detail.textContent = "已摄入 " + formatNumber(value) + " " + unit;
      meter.classList.remove("is-over");
      return;
    }
    const consumed = Number(value) || 0;
    const goal = Number(target) || 0;
    const pct = goal > 0 ? Math.round((consumed / goal) * 100) : 0;
    const over = consumed > goal;
    bar.max = goal || 1;
    bar.value = Math.min(consumed, goal || 1);
    bar.setAttribute("aria-valuetext", label + "已摄入 " + formatNumber(consumed) +
      " / " + formatNumber(goal) + " " + unit + "，" + pct + "%");
    percent.textContent = pct + "%";
    const remaining = goal - consumed;
    detail.textContent = over
      ? "已超出 " + formatNumber(Math.abs(remaining)) + " " + unit
      : "还剩 " + formatNumber(remaining) + " " + unit;
    meter.classList.toggle("is-over", over);
  }

  function renderRecommendations(rows) {
    recommendList.textContent = "";
    if (!rows.length) {
      recommendEmpty.hidden = false;
      recommendEmpty.textContent = "按现在的食材和条件，暂时没挑到合适的菜。可以先补几样食材，再试一次。";
      return;
    }
    recommendEmpty.hidden = true;
    for (const row of rows) {
      const recipe = row.recipe || {};
      const article = document.createElement("article");
      article.className = "recommend-item";

      const head = document.createElement("div");
      head.className = "recommend-item-head";
      const title = document.createElement("h3");
      const link = document.createElement("a");
      link.className = "recommend-link";
      link.href = "/ui/recipe/" + encodeURIComponent(recipe.id);
      link.textContent = recipe.title || "未命名菜谱";
      title.appendChild(link);
      const fit = document.createElement("span");
      fit.className = "recommend-goal";
      fit.textContent = "目标匹配 " + Math.round((Number(row.goal_fit) || 0) * 100) + "%";
      head.append(title, fit);

      const rating = Number(recipe.rating_avg) || 0;
      const stars = rating > 0
        ? "★".repeat(Math.max(0, Math.min(5, Math.round(rating)))) + "☆".repeat(5 - Math.max(0, Math.min(5, Math.round(rating)))) + " 好吃"
        : "还没有评分";
      const flavors = (recipe.flavor_tags || []).join(" · ");
      const tasty = document.createElement("p");
      tasty.className = "recommend-tasty";
      tasty.textContent = [stars, flavors, formatNumber(recipe.calories_kcal) + " kcal"]
        .filter(Boolean).join(" · ");

      const nutrition = document.createElement("p");
      nutrition.className = "recommend-nutrition";
      nutrition.textContent =
        formatNumber(recipe.calories_kcal) + " kcal · 蛋白质 " +
        formatNumber(recipe.protein_g) + " g";

      const matched = (row.matched_ingredients || []).join("、") || "无";
      const missing = (row.missing_ingredients || []).join("、") || "无";
      const detail = document.createElement("p");
      detail.className = "recommend-detail";
      detail.textContent =
        "匹配食材：" + matched + " · 缺少食材：" + missing +
        " · 预计用时：" + formatNumber(recipe.time_minutes) + " 分钟";

      const reason = document.createElement("p");
      reason.className = "recommend-reason";
      reason.textContent = row.reason || "";
      article.append(head, tasty, nutrition, detail);
      if (row.reason) article.appendChild(reason);
      recommendList.appendChild(article);
    }
  }

  function selectedRecipe() {
    const id = Number(recipeSelect.value);
    return state.recipes.find((recipe) => Number(recipe.id) === id) || null;
  }

  function fillRecipeOptions() {
    recipeSelect.textContent = "";
    if (!state.recipes.length) {
      const option = document.createElement("option");
      option.value = "";
      option.textContent = "还没有可选菜谱";
      option.disabled = true;
      option.selected = true;
      recipeSelect.appendChild(option);
      recipeSelect.disabled = true;
      mealSubmit.disabled = true;
      mealPreview.textContent = "还没有可选菜谱，先在聊天里生成或添加一道菜。";
      return;
    }
    for (const recipe of state.recipes) {
      const option = document.createElement("option");
      option.value = String(recipe.id);
      option.textContent =
        recipe.title + " · " + formatNumber(recipe.calories_kcal) + " kcal / 份";
      recipeSelect.appendChild(option);
    }
    recipeSelect.disabled = false;
    mealSubmit.disabled = false;

    const requested = Number(new URLSearchParams(window.location.search).get("recipe"));
    if (Number.isFinite(requested) && state.recipes.some((recipe) => Number(recipe.id) === requested)) {
      recipeSelect.value = String(requested);
      setStatus(mealStatus, "已帮你选好菜谱。确认餐次和份数后记下这餐。", "success");
    }
    syncMealPreview();
  }

  function syncMealPreview() {
    const recipe = selectedRecipe();
    const count = Number(servings.value);
    if (!recipe) {
      mealPreview.textContent = "";
      return;
    }
    if (!Number.isFinite(count) || count <= 0) {
      mealPreview.textContent = "份数需要大于 0。";
      return;
    }
    mealPreview.textContent =
      "这餐约 " + formatNumber(recipe.calories_kcal * count) + " kcal，蛋白质 " +
      formatNumber(recipe.protein_g * count) + " g。";
  }

  function renderMeals(meals) {
    state.meals = meals;
    mealList.textContent = "";
    mealCount.textContent = "共 " + meals.length + " 条";
    mealEmpty.hidden = meals.length > 0;
    for (const meal of meals) {
      const li = document.createElement("li");
      li.className = "meal-item";

      const main = document.createElement("div");
      main.className = "meal-main";
      const name = document.createElement("p");
      name.className = "meal-name";
      name.textContent = meal.dish_name || meal.title || "未命名菜";
      const meta = document.createElement("p");
      meta.className = "meal-meta";
      const label = MEAL_LABELS[meal.meal_type] || meal.meal_type || "一餐";
      const time = formatTime(meal.eaten_at);
      meta.textContent =
        label + " · " + formatNumber(meal.servings) + " 份 · " +
        formatNumber(meal.calories_kcal) + " kcal · 蛋白质 " +
        formatNumber(meal.protein_g) + " g" + (time ? " · " + time : "");
      main.append(name, meta);

      const undo = document.createElement("button");
      undo.type = "button";
      undo.className = "ghost-button meal-undo";
      undo.dataset.mealId = String(meal.id);
      undo.textContent = "撤销";
      undo.setAttribute("aria-label", "撤销" + label + "的" + (meal.dish_name || "这一餐"));
      li.append(main, undo);
      mealList.appendChild(li);
    }
  }

  function renderWeight(history) {
    const records = history.records || [];
    const trend = history.trend || [];
    const hasRecords = records.length > 0;

    weightEmpty.hidden = hasRecords;
    weightChartWrap.hidden = !hasRecords;
    weightHistoryEmpty.hidden = hasRecords;
    weightHistory.textContent = "";

    if (!hasRecords) {
      latestWeight.textContent = "还没记录";
      weightChange.textContent = "还没有上次记录";
      weightTarget.textContent = history.target_weight_kg === null || history.target_weight_kg === undefined
        ? "还没设目标体重"
        : "目标 " + formatNumber(history.target_weight_kg) + " kg";
      weightTrendBadge.hidden = true;
      weightChartLine.setAttribute("points", "");
      weightChartGrid.textContent = "";
      weightChartPoints.textContent = "";
      weightChartLabels.textContent = "";
      weightChartDesc.textContent = "";
      return;
    }

    latestWeight.textContent = formatNumber(history.latest_weight_kg) + " kg";
    weightChange.textContent = history.change_kg === null || history.change_kg === undefined
      ? "还没有上次记录"
      : "比上次 " + formatSignedChange(history.change_kg) + " kg";
    if (history.target_weight_kg !== null && history.target_weight_kg !== undefined &&
        history.distance_to_target_kg !== null && history.distance_to_target_kg !== undefined) {
      weightTarget.textContent = "距目标还有 " + formatNumber(history.distance_to_target_kg) + " kg";
    } else {
      weightTarget.textContent = "还没设目标体重";
    }
    const direction = history.trend_direction;
    if (direction && TREND_LABELS[direction]) {
      weightTrendBadge.textContent = "趋势：" + TREND_LABELS[direction];
      weightTrendBadge.hidden = false;
    } else {
      weightTrendBadge.hidden = true;
    }

    for (const record of records.slice().reverse()) {
      const li = document.createElement("li");
      const date = document.createElement("span");
      date.className = "record-date";
      date.textContent = formatRecordDate(record.recorded_at);
      const weight = document.createElement("span");
      weight.className = "record-weight";
      weight.textContent = formatNumber(record.weight_kg) + " kg";
      li.append(date, weight);
      weightHistory.appendChild(li);
    }
    renderWeightChart(trend, history.trend_direction);
  }

  function svgElement(tag, attributes) {
    const element = document.createElementNS(SVG_NS, tag);
    for (const [name, value] of Object.entries(attributes || {})) {
      element.setAttribute(name, String(value));
    }
    return element;
  }

  function renderWeightChart(trend, direction) {
    weightChartGrid.textContent = "";
    weightChartPoints.textContent = "";
    weightChartLabels.textContent = "";
    weightChartLine.setAttribute("points", "");
    if (!trend.length) return;

    const width = 640;
    const height = 250;
    const left = 58;
    const right = 20;
    const top = 22;
    const bottom = 40;
    const plotWidth = width - left - right;
    const plotHeight = height - top - bottom;
    const values = trend.map((point) => Number(point.weight_kg));
    const minValue = Math.min(...values);
    const maxValue = Math.max(...values);
    const span = maxValue - minValue;
    const pad = span === 0 ? 1 : Math.max(span * 0.18, 0.5);
    const low = minValue - pad;
    const high = maxValue + pad;

    const xFor = (index) => trend.length === 1
      ? left + plotWidth / 2
      : left + (index / (trend.length - 1)) * plotWidth;
    const yFor = (value) => top + ((high - value) / (high - low)) * plotHeight;

    for (const amount of [high, (high + low) / 2, low]) {
      const y = yFor(amount);
      weightChartGrid.appendChild(svgElement("line", {
        class: "chart-grid-line", x1: left, x2: width - right, y1: y, y2: y,
      }));
      const label = svgElement("text", {
        class: "chart-axis-label", x: left - 9, y: y + 4, "text-anchor": "end",
      });
      label.textContent = formatNumber(amount);
      weightChartGrid.appendChild(label);
    }

    const points = trend.map((point, index) => ({
      x: xFor(index),
      y: yFor(Number(point.weight_kg)),
      point,
      index,
    }));
    if (points.length >= 2) {
      weightChartLine.setAttribute("points", points.map((p) => p.x + "," + p.y).join(" "));
    }
    for (const point of points) {
      weightChartPoints.appendChild(svgElement("circle", {
        class: "chart-point" + (point.index === points.length - 1 ? " chart-point-last" : ""),
        cx: point.x,
        cy: point.y,
        r: point.index === points.length - 1 ? 5 : 4,
      }));
    }

    const dateIndexes = points.length === 1 ? [0] : [0, points.length - 1];
    for (const index of [...new Set(dateIndexes)]) {
      const label = svgElement("text", {
        class: "chart-axis-label", x: points[index].x, y: height - 14, "text-anchor": "middle",
      });
      label.textContent = formatShortDay(points[index].point.date);
      weightChartLabels.appendChild(label);
    }

    const first = trend[0];
    const last = trend[trend.length - 1];
    const directionText = TREND_LABELS[direction] || "待观察";
    weightChartDesc.textContent =
      "共 " + trend.length + " 次记录，从 " + formatNumber(first.weight_kg) +
      " kg 到 " + formatNumber(last.weight_kg) + " kg，趋势" + directionText + "。";
  }

  function reminderWhen(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleString("zh-CN", {
      month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false,
    });
  }

  function expiringWhen(daysLeft) {
    const days = Number(daysLeft);
    if (!Number.isFinite(days)) return "快过期";
    if (days < 0) return "已过期 " + Math.abs(days) + " 天";
    if (days === 0) return "今天到期";
    return days + " 天后到期";
  }

  async function dismissReminder(reminderId, button) {
    button.disabled = true;
    button.textContent = "正在标记…";
    try {
      await api("/api/reminders/" + encodeURIComponent(reminderId) + "/done", { method: "POST" });
      await loadReminders();
      setStatus(reminderStatus, "已标记为已读。", "success");
    } catch (error) {
      button.disabled = false;
      button.textContent = "知道了";
      setStatus(reminderStatus, error.message || "提醒没有标记成功，请稍后再试。", "error");
    }
  }

  function renderReminders(data) {
    const due = Array.isArray(data && data.due) ? data.due : [];
    const expiring = Array.isArray(data && data.expiring) ? data.expiring : [];
    reminderDueList.textContent = "";
    reminderExpiringList.textContent = "";
    reminderCard.hidden = due.length === 0 && expiring.length === 0;
    reminderDueWrap.hidden = due.length === 0;
    reminderExpiringWrap.hidden = expiring.length === 0;
    for (const item of due) {
      const li = document.createElement("li");
      li.className = "reminder-item";
      const copy = document.createElement("div");
      copy.className = "reminder-copy";
      const text = document.createElement("p");
      text.className = "reminder-text";
      text.textContent = item.text || "到点提醒";
      const meta = document.createElement("span");
      meta.className = "reminder-meta";
      const when = reminderWhen(item.remind_at);
      meta.textContent = when ? when + " 到点" : "已到点";
      copy.append(text, meta);
      const button = document.createElement("button");
      button.type = "button";
      button.className = "ghost-button reminder-done-button";
      button.textContent = "知道了";
      button.setAttribute("aria-label", "把提醒标记为已读：" + (item.text || "到点提醒"));
      button.addEventListener("click", () => { void dismissReminder(item.id, button); });
      li.append(copy, button);
      reminderDueList.appendChild(li);
    }
    for (const item of expiring) {
      const li = document.createElement("li");
      li.className = "reminder-item";
      const copy = document.createElement("div");
      copy.className = "reminder-copy";
      const text = document.createElement("p");
      text.className = "reminder-text";
      const quantity = Number(item.quantity);
      const amount = Number.isFinite(quantity) ? quantity + (item.unit || "") : "";
      text.textContent = [item.name || "食材", amount].filter(Boolean).join(" · ");
      const meta = document.createElement("span");
      meta.className = "reminder-meta";
      meta.textContent = expiringWhen(item.days_left);
      copy.append(text, meta);
      li.appendChild(copy);
      reminderExpiringList.appendChild(li);
    }
  }

  async function loadReminders() {
    try {
      renderReminders(await api("/api/reminders?limit=20"));
    } catch (error) {
      reminderCard.hidden = false;
      setStatus(reminderStatus, error.message || "提醒暂时没加载出来。", "error");
    }
  }

  async function loadDay() {
    const progress = await api("/api/fitness/progress");
    const meals = await api(
      "/api/fitness/meals?date=" + encodeURIComponent(progress.date || localDateString())
    );
    state.day = progress;
    renderProgress(progress);
    renderMeals(meals);
  }

  async function loadWeight() {
    const history = await api("/api/fitness/weight?limit=30");
    renderWeight(history);
  }

  async function loadAll() {
    loadingBox.hidden = false;
    errorBox.hidden = true;
    page.hidden = true;
    try {
      const progress = await api("/api/fitness/progress");
      const date = progress.date || localDateString();
      const [meals, weight, recipes] = await Promise.all([
        api("/api/fitness/meals?date=" + encodeURIComponent(date)),
        api("/api/fitness/weight?limit=30"),
        api("/api/recipes"),
      ]);
      state.day = progress;
      state.recipes = Array.isArray(recipes) ? recipes : [];
      renderProgress(progress);
      renderMeals(meals);
      renderWeight(weight);
      fillRecipeOptions();
      showPage();
      void loadReminders();
      const requested = new URLSearchParams(window.location.search).get("recipe");
      if (requested) {
        const formCard = recipeSelect.closest(".meal-form-card");
        if (formCard) formCard.scrollIntoView({ block: "center" });
      }
    } catch (error) {
      showError(error.message || "今日进度加载失败，请稍后重试。");
    }
  }

  mealForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    setStatus(mealStatus, "", "");
    const recipe = selectedRecipe();
    const count = Number(servings.value);
    if (!recipe) {
      setStatus(mealStatus, "请先选一道菜谱。", "error");
      recipeSelect.focus();
      return;
    }
    if (!Number.isFinite(count) || count <= 0 || count > 20) {
      setStatus(mealStatus, "份数需要大于 0，最多 20 份。", "error");
      servings.focus();
      return;
    }
    mealSubmit.disabled = true;
    const originalLabel = mealSubmit.textContent;
    mealSubmit.textContent = "正在记…";
    try {
      await api("/api/fitness/meals", {
        method: "POST",
        body: JSON.stringify({
          recipe_id: Number(recipe.id),
          meal_type: mealType.value,
          servings: count,
        }),
      });
      await loadDay();
      setStatus(mealStatus, "已记下这餐，今日进度已更新。", "success");
    } catch (error) {
      setStatus(mealStatus, error.message || "这餐没有记上，请稍后再试。", "error");
    } finally {
      mealSubmit.disabled = false;
      mealSubmit.textContent = originalLabel;
    }
  });

  mealList.addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-meal-id]");
    if (!button) return;
    setStatus(mealStatus, "", "");
    button.disabled = true;
    button.textContent = "撤销中…";
    try {
      await api("/api/fitness/meals/" + encodeURIComponent(button.dataset.mealId), {
        method: "DELETE",
      });
      await loadDay();
      setStatus(mealStatus, "已撤销这条饮食记录。", "success");
    } catch (error) {
      button.disabled = false;
      button.textContent = "撤销";
      setStatus(mealStatus, error.message || "没有撤销成功，请稍后再试。", "error");
    }
  });

  weightForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    setStatus(weightStatus, "", "");
    const weight = Number(weightInput.value);
    if (!Number.isFinite(weight) || weight < 25 || weight > 300) {
      setStatus(weightStatus, "请输入 25 到 300 kg 之间的体重。", "error");
      weightInput.focus();
      return;
    }
    weightSubmit.disabled = true;
    const originalLabel = weightSubmit.textContent;
    weightSubmit.textContent = "正在记…";
    try {
      const result = await api("/api/fitness/weight", {
        method: "POST",
        body: JSON.stringify({ weight_kg: weight }),
      });
      await loadWeight();
      weightInput.value = "";
      setStatus(weightStatus, "已记录体重 " + formatNumber(result.weight_kg) + " kg。", "success");
    } catch (error) {
      setStatus(weightStatus, error.message || "体重没有记上，请稍后再试。", "error");
    } finally {
      weightSubmit.disabled = false;
      weightSubmit.textContent = originalLabel;
    }
  });

  recipeSelect.addEventListener("change", syncMealPreview);
  servings.addEventListener("input", syncMealPreview);
  recommendBtn.addEventListener("click", async () => {
    setStatus(recommendStatus, "", "");
    recommendList.textContent = "";
    if (!state.day || state.day.calories.target === null || state.day.calories.target === undefined) {
      recommendEmpty.hidden = true;
      setStatus(recommendStatus, "先完善健身档案，再按目标推荐。", "error");
      return;
    }
    recommendBtn.disabled = true;
    const originalLabel = recommendBtn.textContent;
    recommendBtn.textContent = "正在挑选…";
    recommendEmpty.hidden = true;
    try {
      const craving = Boolean(cravingToggle && cravingToggle.checked);
      const data = await api("/api/recipes/recommend", {
        method: "POST",
        body: JSON.stringify(craving ? { limit: 3, craving: true } : { limit: 3 }),
      });
      const rows = Array.isArray(data.recommendations) ? data.recommendations : [];
      renderRecommendations(rows);
      if (rows.length) {
        const suffix = craving && data.remaining_kcal !== undefined
          ? " · 今天还剩 " + formatNumber(data.remaining_kcal) + " kcal"
          : "";
        setStatus(recommendStatus, "已按你的" + (craving ? "解馋" : "目标") + "排出 " + rows.length + " 道菜" + suffix + "。", "success");
      } else {
        setStatus(recommendStatus, "按现在的食材和条件，暂时没挑到合适的菜。", "error");
      }
    } catch (error) {
      recommendEmpty.hidden = true;
      setStatus(recommendStatus, error.message || "推荐没出来，请稍后再试。", "error");
    } finally {
      recommendBtn.disabled = false;
      recommendBtn.textContent = originalLabel;
    }
  });
  retryBtn.addEventListener("click", loadAll);
  void weightChart;
  void loadAll();
})();
