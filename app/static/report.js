(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const loading = $("reportLoading");
  const errorBox = $("reportError");
  const errorText = $("reportErrorText");
  const page = $("reportPage");
  const retryBtn = $("reportRetryBtn");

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

  function renderWeightChart(weight) {
    const wrap = $("reportWeightChartWrap");
    if (!wrap) return;
    const series = Array.isArray(weight && weight.series) ? weight.series : [];
    if (series.length < 2) {
      wrap.hidden = true;
      return;
    }
    wrap.hidden = false;
    const values = series.map((point) => Number(point.weight_kg));
    const min = Math.min(...values);
    const max = Math.max(...values);
    const pad = Math.max(0.5, (max - min) * 0.2);
    const low = min - pad;
    const high = max + pad;
    const width = 600, height = 190, left = 54, right = 20, top = 20, bottom = 34;
    const xAt = (index) => left + ((width - left - right) * index) / (series.length - 1);
    const yAt = (value) => top + ((high - value) / (high - low)) * (height - top - bottom);
    const line = $("reportWeightLine");
    const area = $("reportWeightArea");
    const points = $("reportWeightPoints");
    const labels = $("reportWeightLabels");
    const grid = $("reportWeightGrid");
    const linePoints = series.map((point, index) => `${xAt(index)},${yAt(Number(point.weight_kg))}`).join(" ");
    line.setAttribute("points", linePoints);
    const baseline = height - bottom;
    area.setAttribute("points", `${xAt(0)},${baseline} ${linePoints} ${xAt(series.length - 1)},${baseline}`);
    points.replaceChildren();
    labels.replaceChildren();
    grid.replaceChildren();
    const svgNS = "http://www.w3.org/2000/svg";
    for (const value of [min, max]) {
      const row = document.createElementNS(svgNS, "line");
      row.setAttribute("x1", String(left));
      row.setAttribute("x2", String(width - right));
      row.setAttribute("y1", String(yAt(value)));
      row.setAttribute("y2", String(yAt(value)));
      row.setAttribute("stroke", "#e5e8e2");
      grid.appendChild(row);
      const tick = document.createElementNS(svgNS, "text");
      tick.setAttribute("x", "6");
      tick.setAttribute("y", String(yAt(value) + 4));
      tick.setAttribute("font-size", "11");
      tick.setAttribute("fill", "#68766e");
      tick.textContent = value.toFixed(1);
      grid.appendChild(tick);
    }
    series.forEach((point, index) => {
      const x = xAt(index);
      const y = yAt(Number(point.weight_kg));
      const dot = document.createElementNS(svgNS, "circle");
      dot.setAttribute("cx", String(x));
      dot.setAttribute("cy", String(y));
      dot.setAttribute("r", "4");
      dot.setAttribute("fill", "#2e7d5b");
      points.appendChild(dot);
      const valueText = document.createElementNS(svgNS, "text");
      valueText.setAttribute("x", String(x));
      valueText.setAttribute("y", String(y - 9));
      valueText.setAttribute("text-anchor", "middle");
      valueText.setAttribute("font-size", "11");
      valueText.setAttribute("fill", "#1e2b25");
      valueText.textContent = Number(point.weight_kg).toFixed(1);
      labels.appendChild(valueText);
      if (index === 0 || index === series.length - 1 || series.length <= 5) {
        const dateText = document.createElementNS(svgNS, "text");
        dateText.setAttribute("x", String(x));
        dateText.setAttribute("y", String(height - 8));
        dateText.setAttribute("text-anchor", "middle");
        dateText.setAttribute("font-size", "11");
        dateText.setAttribute("fill", "#68766e");
        dateText.textContent = String(point.date).slice(5);
        labels.appendChild(dateText);
      }
    });
    $("reportWeightChartDesc").textContent = series
      .map((point) => `${point.date} ${Number(point.weight_kg).toFixed(1)} kg`)
      .join("；");
  }

  function render(report) {
    $("reportPeriod").textContent = `${report.start_date} ～ ${report.end_date}（共 ${report.days} 天）`;
    $("reportDays").textContent = `${report.recorded_days} / ${report.days} 天`;
    $("reportCalories").textContent = numberText(report.meals.avg_calories_kcal, "kcal");
    $("reportProtein").textContent = numberText(report.meals.avg_protein_g, "g");
    $("reportWeightChange").textContent = weightText(report.weight.change_kg);
    renderWeightChart(report.weight);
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
