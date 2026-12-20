(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);

  async function errorText(response) {
    let data = null;
    try { data = await response.json(); } catch (_error) { /* ignore */ }
    if (data && typeof data.detail === "string") return data.detail;
    if (data && Array.isArray(data.detail)) return data.detail.map((x) => x.msg || "").join("；");
    return "操作没有成功，请稍后再试。";
  }
  async function api(path, options = {}) {
    let response;
    try { response = await fetch(path, options); } catch (_error) { throw new Error("网络开小差了，请稍后再试。"); }
    if (response.status === 401) { window.location.href = "/ui"; throw new Error("请先登录。"); }
    if (!response.ok) throw new Error(await errorText(response));
    return response.status === 204 ? null : response.json();
  }
  function clear(el) { el.textContent = ""; }
  function listItem(text) {
    const li = document.createElement("li");
    li.textContent = text;
    return li;
  }
  function setStatus(text, kind) {
    const el = $("tagsStatus");
    el.textContent = text || "";
    el.classList.toggle("is-error", kind === "error");
    el.classList.toggle("is-success", kind === "success");
  }
  const LIMIT_LABELS = {
    sodium_mg: ["钠上限", "mg/天"],
    added_sugar_g: ["添加糖上限", "g/天"],
    purine_mg: ["嘌呤上限（估算）", "mg/天"],
    fat_g: ["脂肪参考上限", "g/天"],
    gi_high: ["高 GI 警戒线", "（GI ≥ 此值提醒）"],
  };
  let currentTags = [];

  function renderOptions(options) {
    const box = $("chronicOptions");
    clear(box);
    for (const item of options) {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = item.code;
      input.checked = currentTags.includes(item.code);
      input.addEventListener("change", () => {
        currentTags = Array.from(box.querySelectorAll("input:checked")).map((el) => el.value);
      });
      label.append(input, document.createTextNode(item.label));
      box.appendChild(label);
    }
    currentTags = Array.from(box.querySelectorAll("input:checked")).map((el) => el.value);
  }

  function renderLimits(limits, enabled) {
    const list = $("limitsList");
    clear(list);
    let shown = 0;
    for (const [key, value] of Object.entries(limits || {})) {
      if (value === null || value === undefined) continue;
      shown += 1;
      const [label, unit] = LIMIT_LABELS[key] || [key, ""];
      list.appendChild(listItem(label + "：" + value + " " + unit));
    }
    if (!shown) list.appendChild(listItem(enabled ? "当前标签没有额外数值上限，按通用饮食原则即可。" : "先勾选慢病标签并保存，才会出现对应的每日上限。"));
  }

  function renderAdvice(items) {
    const list = $("orderAdvice");
    clear(list);
    for (const text of items || []) list.appendChild(listItem(text));
  }

  function renderRedBlack(data) {
    const box = $("redBlackLists");
    clear(box);
    if (!data || !data.enabled) {
      box.textContent = (data && data.message) || "先在档案里选择慢病标签，再查看红黑榜。";
      return;
    }
    for (const group of data.lists || []) {
      const wrap = document.createElement("div");
      wrap.className = "sdd-tag-block";
      const heading = document.createElement("h3");
      heading.textContent = group.label + " · 红黑榜";
      const focus = document.createElement("p");
      focus.className = "field-hint";
      focus.textContent = group.focus || "";
      wrap.append(heading, focus);
      const redTitle = document.createElement("p");
      redTitle.textContent = "红榜（相对更适合的常见食材）";
      wrap.appendChild(redTitle);
      const redList = document.createElement("ul");
      redList.className = "sdd-chip-list";
      for (const red of group.red || []) {
        const li = document.createElement("li");
        li.className = "sdd-chip";
        li.textContent = red.name;
        li.title = red.reason || "";
        redList.appendChild(li);
      }
      wrap.appendChild(redList);
      const blackTitle = document.createElement("p");
      blackTitle.textContent = "黑榜（需限制的常见食材）";
      wrap.appendChild(blackTitle);
      const blackList = document.createElement("ul");
      blackList.className = "sdd-chip-list";
      for (const black of group.black || []) {
        const li = document.createElement("li");
        li.className = "sdd-chip is-black";
        li.textContent = black.name;
        li.title = black.reason || "";
        blackList.appendChild(li);
      }
      wrap.appendChild(blackList);
      box.appendChild(wrap);
    }
    const note = document.createElement("p");
    note.className = "field-hint";
    note.textContent = data.note || "";
    box.appendChild(note);
  }

  function renderReview(review) {
    const summary = $("riskReviewSummary");
    clear(summary);
    const exceeded = review.exceeded_days || {};
    const entries = [
      ["添加糖超限", (exceeded.added_sugar_g || 0) + " 天"],
      ["钠超限", (exceeded.sodium_mg || 0) + " 天"],
      ["嘌呤超限", (exceeded.purine_mg || 0) + " 天"],
      ["脂肪超限", (exceeded.fat_g || 0) + " 天"],
    ];
    for (const [label, value] of entries) {
      const card = document.createElement("div");
      card.className = "sdd-number";
      const strong = document.createElement("strong");
      strong.textContent = value;
      const span = document.createElement("span");
      span.textContent = label;
      card.append(strong, span);
      summary.appendChild(card);
    }
    const advice = $("riskReviewAdvice");
    clear(advice);
    for (const text of review.advice || []) advice.appendChild(listItem(text));
    const wrap = $("riskReviewDays");
    clear(wrap);
    const rows = review.days || [];
    if (!rows.length) {
      wrap.textContent = "最近 7 天还没有饮食记录，无法复盘。";
      return;
    }
    const table = document.createElement("table");
    const head = document.createElement("thead");
    const hr = document.createElement("tr");
    for (const text of ["日期", "餐数", "热量 kcal", "蛋白质 g", "添加糖 g", "钠 mg", "嘌呤 mg（估算）", "脂肪 g", "超限项", "单餐风险提示"]) {
      const th = document.createElement("th");
      th.textContent = text;
      hr.appendChild(th);
    }
    head.appendChild(hr);
    table.appendChild(head);
    const body = document.createElement("tbody");
    const names = { added_sugar_g: "添加糖", sodium_mg: "钠", purine_mg: "嘌呤", fat_g: "脂肪" };
    for (const row of rows) {
      const tr = document.createElement("tr");
      const totals = row.totals || {};
      const values = [
        row.date, row.meal_count, totals.calories_kcal, totals.protein_g,
        totals.added_sugar_g, totals.sodium_mg, totals.purine_mg, totals.fat_g,
        (row.exceeded || []).map((key) => names[key] || key).join("、") || "—",
        String(row.warning_count || 0),
      ];
      for (const value of values) {
        const td = document.createElement("td");
        td.textContent = value === null || value === undefined ? "—" : String(value);
        tr.appendChild(td);
      }
      body.appendChild(tr);
    }
    table.appendChild(body);
    wrap.appendChild(table);
  }

  let retryLoading = false;
  async function loadAll() {
    if (retryLoading) return;
    retryLoading = true;
    $("rulesError").hidden = true;
    try {
      const [rules, redBlack, review] = await Promise.all([
        api("/api/medical/rules"),
        api("/api/medical/red-black-list"),
        api("/api/medical/risk-review"),
      ]);
      currentTags = Array.isArray(rules.tags) ? rules.tags : [];
      renderOptions(rules.options || []);
      renderLimits(rules.limits || {}, currentTags.length > 0);
      renderAdvice(rules.meal_order_advice || []);
      renderRedBlack(redBlack);
      renderReview(review);
      $("rulesDisclaimer").textContent = rules.disclaimer || "";
      $("rulesLoading").hidden = true;
      $("rulesPage").hidden = false;
    } catch (error) {
      $("rulesLoading").hidden = true;
      $("rulesPage").hidden = true;
      $("rulesErrorText").textContent = error.message || "加载失败，请稍后再试。";
      $("rulesError").hidden = false;
    } finally {
      retryLoading = false;
    }
  }

  $("saveTagsBtn").addEventListener("click", async () => {
    const box = $("chronicOptions");
    const box2 = $("chronicOptions");
    const tags = Array.from(box.querySelectorAll("input:checked")).map((el) => el.value);
    box2.querySelectorAll("input").forEach((el) => { el.disabled = true; });
    $("saveTagsBtn").disabled = true;
    setStatus("正在保存…", "");
    try {
      const result = await api("/api/medical/chronic-tags", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tags }),
      });
      setStatus(result.message || "已保存。", "success");
      await loadAll();
    } catch (error) {
      setStatus(error.message || "保存失败，请稍后再试。", "error");
    } finally {
      $("saveTagsBtn").disabled = false;
      box.querySelectorAll("input").forEach((el) => { el.disabled = false; });
    }
  });
  $("rulesRetryBtn").addEventListener("click", loadAll);
  loadAll();
})();
