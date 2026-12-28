(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const monthInput = $("monthlyMonth");
  const monthBtn = $("monthlyBtn");
  const reportSection = $("monthlyReportSection");
  const shownMonth = $("monthlyShownMonth");
  const now = new Date();
  if (monthInput && !monthInput.value) {
    monthInput.value = now.getFullYear() + "-" + String(now.getMonth() + 1).padStart(2, "0");
  }
  let lastSuccessMonth = "";
  let requestSeq = 0;
  let controller = null;

  function tr(source, params) {
    if (!source) return source || "";
    if (window.FridgeChefI18n) return window.FridgeChefI18n.t(source, params);
    if (!params) return source;
    return source.replace(/\{(\w+)\}/g, (match, key) => (
      Object.prototype.hasOwnProperty.call(params, key) ? String(params[key]) : match
    ));
  }

  async function errorText(response) {
    let data = null;
    try { data = await response.json(); } catch (_error) { /* ignore */ }
    if (data && typeof data.detail === "string") return data.detail;
    return tr("读取失败，请稍后再试。");
  }
  async function api(path, options = {}) {
    let response;
    try {
      response = await fetch(path, options);
    } catch (error) {
      if (error && error.name === "AbortError") throw error;
      throw new Error(tr("网络开小差了，请稍后再试。"));
    }
    if (response.status === 401) throw new Error(tr("请先登录。"));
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
    span.textContent = tr(label);
    div.append(strong, span);
    return div;
  }
  function setStatus(text, isError) {
    const el = $("monthlyStatus");
    el.textContent = text;
    el.classList.toggle("is-error", Boolean(isError));
  }
  function setLoading(loading) {
    monthBtn.disabled = loading;
    monthBtn.setAttribute("aria-busy", loading ? "true" : "false");
    if (reportSection) reportSection.setAttribute("aria-busy", loading ? "true" : "false");
  }
  function validateMonth(raw) {
    const match = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(raw);
    if (!match) return tr("月份格式应为 YYYY-MM，例如 2026-12。");
    const year = Number(match[1]);
    const month = Number(match[2]);
    const today = new Date();
    const currentYear = today.getFullYear();
    const currentMonth = today.getMonth() + 1;
    if (year > currentYear || (year === currentYear && month > currentMonth)) {
      return tr("不能查询未来月份，请选择不晚于当前月的月份。");
    }
    return "";
  }
  function withShownMonth(text) {
    if (!lastSuccessMonth) return text;
    return text + " " + tr("当前仍显示 {month} 的月报。", { month: lastSuccessMonth });
  }

  async function loadMonthly() {
    const month = monthInput.value.trim();
    const validation = validateMonth(month);
    if (validation) {
      if (controller) {
        controller.abort();
        controller = null;
      }
      requestSeq += 1;
      setLoading(false);
      monthInput.setAttribute("aria-invalid", "true");
      setStatus(withShownMonth(validation), true);
      return;
    }
    monthInput.removeAttribute("aria-invalid");
    if (controller) controller.abort();
    const currentController = new AbortController();
    controller = currentController;
    const requestId = ++requestSeq;
    setLoading(true);
    setStatus(
      tr("正在读取 {month} 月报…", { month })
        + (lastSuccessMonth ? " " + tr("当前显示 {month} 的月报。", { month: lastSuccessMonth }) : ""),
      false,
    );
    try {
      const data = await api(
        "/api/fitness/report/monthly?month=" + encodeURIComponent(month),
        { signal: currentController.signal },
      );
      if (requestId !== requestSeq || currentController.signal.aborted) return;
      const box = $("monthlyNumbers");
      const suggest = $("monthlySuggestions");
      box.textContent = "";
      suggest.textContent = "";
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
        ? tr("这个月记录 {recorded} 天，日均值只按有记录的天数平均；数值均为估算。", {
          recorded: data.recorded_days,
        })
        : tr("这个月只记录了 {recorded} 天（少于 3 天），数据不足，日均值只代表已记录的日子。", {
          recorded: data.recorded_days,
        });
      for (const text of data.suggestions || []) {
        const li = document.createElement("li");
        li.textContent = text;
        suggest.appendChild(li);
      }
      lastSuccessMonth = data.month || month;
      shownMonth.textContent = tr("当前显示 {month} 的月报。", { month: lastSuccessMonth });
      shownMonth.hidden = false;
      setStatus(tr("已更新 {month} 的月报。", { month: data.month }), false);
    } catch (error) {
      if (error && error.name === "AbortError") return;
      if (requestId !== requestSeq || currentController.signal.aborted) return;
      setStatus(withShownMonth(error.message || tr("月报读取失败。")), true);
    } finally {
      if (requestId === requestSeq) {
        controller = null;
        setLoading(false);
      }
    }
  }

  async function loadRisk() {
    try {
      const direction = await api("/api/profile/direction");
      if (direction.direction !== "medical") {
        $("monthlyRisk").textContent = "";
        return;
      }
      const reminderSummary = await api("/api/medical/reminder");
      const archived = Boolean((reminderSummary.lifecycle || {}).archived);
      const items = (reminderSummary.case_reminders || {}).items || [];
      const hasCaseTags = items.some((item) => item.source === "chronic_tag");
      if (archived || !hasCaseTags) {
        // 风险摘要跟随病例标签，而不是旧的每周提醒开关；归档后不显示。
        $("monthlyRisk").textContent = "";
        return;
      }
      const data = await api("/api/medical/risk-review");
      if (!data.enabled) {
        $("monthlyRisk").textContent = tr("还没有设置慢病标签；可以在「病例录入」里选择后查看近期风险复盘。");
        return;
      }
      const exceeded = data.exceeded_days || {};
      const parts = [];
      if (exceeded.added_sugar_g) parts.push(tr("添加糖超限 {days} 天", { days: exceeded.added_sugar_g }));
      if (exceeded.sodium_mg) parts.push(tr("钠超限 {days} 天", { days: exceeded.sodium_mg }));
      if (exceeded.purine_mg) parts.push(tr("嘌呤超限 {days} 天", { days: exceeded.purine_mg }));
      if (exceeded.fat_g) parts.push(tr("脂肪超限 {days} 天", { days: exceeded.fat_g }));
        $("monthlyRisk").textContent = tr("最近 7 天慢病风险复盘：{parts}。详见「病例录入」页。", {
        parts: parts.join(tr("、")) || tr("没有超限记录"),
      });
    } catch (_error) { /* 不遮挡月报 */ }
  }
  monthBtn.addEventListener("click", loadMonthly);
  monthInput.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    loadMonthly();
  });
  monthInput.addEventListener("input", () => monthInput.removeAttribute("aria-invalid"));
  loadMonthly();
  loadRisk();
})();
