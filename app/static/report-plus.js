(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const monthInput = $("monthlyMonth");
  const now = new Date();
  if (monthInput && !monthInput.value) {
    monthInput.value = now.getFullYear() + "-" + String(now.getMonth() + 1).padStart(2, "0");
  }
  async function errorText(response) {
    let data = null;
    try { data = await response.json(); } catch (_error) { /* ignore */ }
    if (data && typeof data.detail === "string") return data.detail;
    return "读取失败，请稍后再试。";
  }
  async function api(path) {
    let response;
    try { response = await fetch(path); } catch (_error) { throw new Error("网络开小差了，请稍后再试。"); }
    if (response.status === 401) throw new Error("请先登录。");
    if (!response.ok) throw new Error(await errorText(response));
    return response.json();
  }
  function fmt(value, digits = 1) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
    return Number(value).toFixed(digits).replace(/\.0$/, "");
  }
  function card(label, value) {
    const div = document.createElement("div");
    div.className = "sdd-number";
    const strong = document.createElement("strong");
    strong.textContent = value;
    const span = document.createElement("span");
    span.textContent = label;
    div.append(strong, span);
    return div;
  }
  function setStatus(text, isError) {
    const el = $("monthlyStatus");
    el.textContent = text;
    el.classList.toggle("is-error", Boolean(isError));
  }
  async function loadMonthly() {
    const box = $("monthlyNumbers");
    const suggest = $("monthlySuggestions");
    box.textContent = "";
    suggest.textContent = "";
    $("monthlySummary").textContent = "";
    const month = monthInput.value.trim();
    if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(month)) {
      setStatus("月份格式应为 YYYY-MM，例如 2026-12。", true);
      return;
    }
    setStatus("正在读取月报…", false);
    try {
      const data = await api("/api/fitness/report/monthly?month=" + encodeURIComponent(month));
      const avg = data.daily_average || {};
      box.append(
        card("有记录的天数 / 已过天数", data.recorded_days + " / " + data.elapsed_days),
        card("日均热量 kcal", fmt(avg.calories_kcal)),
        card("日均蛋白质 g", fmt(avg.protein_g)),
        card("日均碳水 g", fmt(avg.carbs_g)),
        card("日均脂肪 g", fmt(avg.fat_g)),
        card("日均纤维 g", fmt(avg.fiber_g)),
      );
      $("monthlySummary").textContent = data.data_sufficient
        ? "这个月记录 " + data.recorded_days + " 天，日均值只按有记录的天数平均；数值均为估算。"
        : "这个月只记录了 " + data.recorded_days + " 天（少于 3 天），数据不足，日均值只代表已记录的日子。";
      for (const text of data.suggestions || []) {
        const li = document.createElement("li");
        li.textContent = text;
        suggest.appendChild(li);
      }
      setStatus("已更新 " + data.month + " 月报。", false);
    } catch (error) {
      setStatus(error.message || "月报读取失败。", true);
    }
  }
  async function loadRisk() {
    try {
      const data = await api("/api/medical/risk-review");
      if (!data.enabled) {
        $("monthlyRisk").textContent = "还没有设置慢病标签；可以在「慢病规则」里勾选后查看周度风险复盘。";
        return;
      }
      const exceeded = data.exceeded_days || {};
      const parts = [];
      if (exceeded.added_sugar_g) parts.push("添加糖超限 " + exceeded.added_sugar_g + " 天");
      if (exceeded.sodium_mg) parts.push("钠超限 " + exceeded.sodium_mg + " 天");
      if (exceeded.purine_mg) parts.push("嘌呤超限 " + exceeded.purine_mg + " 天");
      if (exceeded.fat_g) parts.push("脂肪超限 " + exceeded.fat_g + " 天");
      $("monthlyRisk").textContent = "最近 7 天慢病风险复盘：" + (parts.join("、") || "没有超限记录") + "。详见「慢病规则」页。";
    } catch (_error) { /* 不遮挡月报 */ }
  }
  $("monthlyBtn").addEventListener("click", loadMonthly);
  loadMonthly();
  loadRisk();
})();
