(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const loading = $("reportLoading");
  const errorBox = $("reportError");
  const errorText = $("reportErrorText");
  const page = $("reportPage");
  const retryBtn = $("retryBtn");

  function readError(data, fallback) {
    if (data && typeof data.detail === "string") return data.detail;
    if (data && data.message) return data.message;
    return fallback;
  }

  async function api(path) {
    const response = await fetch(path, { headers: { Accept: "application/json" } });
    let data = null;
    try { data = await response.json(); } catch (_error) { data = null; }
    if (response.status === 401) {
      throw new Error("请先在聊天页登录，再回来查看周报。");
    }
    if (!response.ok) throw new Error(readError(data, "周报加载失败了，请稍后再试。"));
    return data;
  }

  function numberText(value, unit) {
    if (value === null || value === undefined) return "—";
    return `${value} ${unit}`;
  }

  function weightText(change) {
    if (change === null || change === undefined) return "暂无体重记录";
    if (change === 0) return "持平";
    return `${change > 0 ? "↑" : "↓"} ${Math.abs(change).toFixed(1)} kg`;
  }

  function render(report) {
    $("reportPeriod").textContent = `${report.start_date} ～ ${report.end_date}（共 ${report.days} 天）`;
    $("reportDays").textContent = `${report.recorded_days} / ${report.days} 天`;
    $("reportCalories").textContent = numberText(report.meals.avg_calories_kcal, "kcal");
    $("reportProtein").textContent = numberText(report.meals.avg_protein_g, "g");
    $("reportWeightChange").textContent = weightText(report.weight.change_kg);
    $("reportTopDish").textContent = report.top_dish
      ? `这周最常吃：${report.top_dish}`
      : "这周还没有常吃的菜。";
    $("reportInsufficient").hidden = Boolean(report.data_sufficient);

    const tbody = $("reportDailyRows");
    tbody.replaceChildren();
    for (const day of report.meals.daily || []) {
      const row = document.createElement("tr");
      const cells = [
        day.date.slice(5),
        String(day.calories_kcal),
        String(day.protein_g),
        String(day.meal_count),
      ];
      cells.forEach((text, index) => {
        const cell = document.createElement(index === 0 ? "th" : "td");
        if (index === 0) cell.scope = "row";
        cell.textContent = text;
        row.appendChild(cell);
      });
      tbody.appendChild(row);
    }

    const suggestions = $("reportSuggestions");
    suggestions.replaceChildren();
    for (const text of report.suggestions || []) {
      const item = document.createElement("li");
      item.textContent = text;
      suggestions.appendChild(item);
    }
  }

  function showError(message) {
    loading.hidden = true;
    page.hidden = true;
    errorBox.hidden = false;
    errorText.textContent = message || "周报加载失败了，请稍后再试。";
  }

  async function load() {
    loading.hidden = false;
    errorBox.hidden = true;
    page.hidden = true;
    try {
      const report = await api("/api/fitness/report/weekly");
      render(report);
      loading.hidden = true;
      page.hidden = false;
    } catch (error) {
      showError(error && error.message);
    }
  }

  retryBtn.addEventListener("click", load);
  load();
})();
