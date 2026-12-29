(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);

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
    if (data && Array.isArray(data.detail)) return data.detail.map((x) => x.msg || "").join("；");
    return tr("操作没有成功，请稍后再试。");
  }
  async function api(path, options = {}) {
    let response;
    try { response = await fetch(path, options); } catch (_error) { throw new Error(tr("网络开小差了，请稍后再试。")); }
    if (response.status === 401) { window.location.href = "/ui"; throw new Error(tr("请先登录。")); }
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
  const medicalReminderState = { summary: null };
  const medicalTodayState = { summary: null };

  function setMedicalTodayMsg(text, kind) {
    setMedicalStatus("medicalTodayStatusMsg", text, kind);
  }

  function renderMedicalToday(summary) {
    medicalTodayState.summary = summary;
    const statusMap = {
      inactive: ["未在医疗方向", "is-inactive"],
      no_tags: ["先补充病例", "is-inactive"],
      no_logs: ["等第一餐记录", ""],
      attention: ["有饮食上限提醒", "is-attention"],
      within_limits: ["在参考范围内", ""],
      done: ["今天全做到了", ""],
    };
    const meta = statusMap[summary.status] || ["进行中", ""];
    const statusEl = $("medicalTodayStatus");
    statusEl.textContent = meta[0];
    statusEl.className = "medical-status-pill " + meta[1];
    $("medicalTodayIntro").textContent = summary.message || "";
    const progress = summary.progress || {};
    const week = summary.week || {};
    const today = summary.today || {};
    const stats = [
      [String(today.meal_count || 0) + " 餐", "今日已记录"],
      [String(progress.completed || 0) + "/" + String(progress.total || 0) + " 项", "今日小行动"],
      [String(week.completed_days || 0) + "/7 天", "近 7 天有行动"],
    ];
    const statBox = $("medicalTodaySummary");
    clear(statBox);
    for (const [value, label] of stats) {
      const div = document.createElement("div");
      div.className = "medical-today-stat";
      const strong = document.createElement("strong");
      strong.textContent = value;
      const span = document.createElement("span");
      span.textContent = label;
      div.append(strong, span);
      statBox.appendChild(div);
    }
    const flagBox = $("medicalTodayFlags");
    clear(flagBox);
    for (const flag of today.flags || []) {
      const li = document.createElement("li");
      li.className = "medical-today-flag";
      const strong = document.createElement("strong");
      strong.textContent = flag.title || "今日上限提醒";
      const span = document.createElement("span");
      span.textContent = flag.message || "";
      li.append(strong, span);
      flagBox.appendChild(li);
    }
    flagBox.hidden = !(today.flags || []).length;
    const actionsBox = $("medicalTodayActions");
    clear(actionsBox);
    const actions = summary.actions || [];
    const completed = new Set((summary.checkin && summary.checkin.action_ids) || []);
    for (const action of actions) {
      const label = document.createElement("label");
      label.className = "medical-action-item";
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = action.id;
      input.checked = completed.has(action.id);
      input.addEventListener("change", () => {
        const count = actionsBox.querySelectorAll("input:checked").length;
        $("saveMedicalTodayBtn").textContent = count ? "保存今天做到的 " + count + " 项" : "保存今天做到的行动";
        setMedicalTodayMsg("有改动，记得点保存。", "");
      });
      const copy = document.createElement("span");
      const title = document.createElement("span");
      title.className = "medical-action-title";
      title.textContent = action.title;
      const detail = document.createElement("span");
      detail.className = "medical-action-detail";
      detail.textContent = (action.tag_label ? action.tag_label + " · " : "") + action.detail;
      copy.append(title, detail);
      label.append(input, copy);
      actionsBox.appendChild(label);
    }
    const hasActions = actions.length > 0 && Boolean(summary.active);
    $("medicalTodaySaveWrap").hidden = !hasActions;
    $("medicalTodayEmpty").hidden = hasActions;
    if (!hasActions) {
      $("medicalTodayEmpty").textContent = summary.active
        ? "完成下方病例选择并保存后，今天的小行动会自动出现在这里。"
        : "切到医疗健康方向、完成病例选择后，今天的小行动才会启用。";
    }
    $("saveMedicalTodayBtn").textContent = progress.completed
      ? "保存今天做到的 " + progress.completed + " 项"
      : "保存今天做到的行动";
    $("medicalTodayWeek").textContent =
      "最近 7 天有 " + (week.completed_days || 0) + " 天至少完成一项小行动。"
      + (today.meal_count ? " 今日已记录 " + today.meal_count + " 餐。" : "")
      + " 小行动是饮食自我管理参考，不替代医生、用药或个体化营养方案。";
    $("medicalTodayNotice").textContent = summary.notice || summary.disclaimer || "";
  }

  async function saveMedicalToday() {
    const btn = $("saveMedicalTodayBtn");
    const ids = Array.from($("medicalTodayActions").querySelectorAll("input:checked")).map((el) => el.value);
    btn.disabled = true;
    setMedicalTodayMsg("正在保存…", "");
    try {
      const summary = await api("/api/medical/today/checkins", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ completed_action_ids: ids }),
      });
      renderMedicalToday(summary);
      setMedicalTodayMsg(ids.length ? "已保存今天做到的 " + ids.length + " 项行动。" : "已清空今天的行动记录。", "success");
    } catch (error) {
      setMedicalTodayMsg(error.message || "保存失败，请稍后再试。", "error");
    } finally {
      btn.disabled = false;
    }
  }

  function setMedicalStatus(id, text, kind) {
    const el = $(id);
    el.textContent = text || "";
    el.classList.toggle("is-error", kind === "error");
    el.classList.toggle("is-success", kind === "success");
  }

  function renderMedicalReminder(summary) {
    medicalReminderState.summary = summary;
    const lifecycle = summary.lifecycle || {};
    const caseReminders = summary.case_reminders || {};
    const items = Array.isArray(caseReminders.items) ? caseReminders.items : [];
    const archived = Boolean(lifecycle.archived);
    const inMedical = Boolean(lifecycle.in_medical);
    const list = $("caseReminderList");
    clear(list);
    let text;
    if (archived) {
      let when = "";
      if (lifecycle.archived_at) {
        const stamp = new Date(lifecycle.archived_at);
        if (!Number.isNaN(stamp.getTime())) {
          when = stamp.toLocaleString("zh-CN", {
            year: "numeric", month: "2-digit", day: "2-digit",
            hour: "2-digit", minute: "2-digit", hour12: false,
          }).replace(/\//g, "-");
        }
      }
      text = "医疗档案已归档" + (when ? "（" + when + "）" : "") + "：按病例的提醒已暂停；病例说明、饮食记录和风险复盘都还在。想继续时点「恢复医疗」。";
    } else if (!items.length) {
      text = "病例里还没有内容。先在下方选择确诊的慢病情况，或填写病例 / 医嘱说明，我再按你填写的病例提醒你。";
    } else {
      text = "下面是根据你填写的慢病标签和病例 / 医嘱说明自动显示的提醒，不再设置固定的每周提醒；只作通用饮食参考，不替代医生，也不调整药物。";
      for (const item of items) {
        const li = document.createElement("li");
        const source = document.createElement("strong");
        source.textContent = item.label || "病例提醒";
        const detail = document.createElement("span");
        detail.textContent = item.text || "";
        li.append(source, detail);
        list.appendChild(li);
      }
    }
    $("medicalReminderText").textContent = text;
    $("archiveMedicalBtn").hidden = !inMedical || archived;
    $("archiveMedicalBtn").disabled = archived;
    $("restoreMedicalBtn").hidden = !archived;
    $("restoreMedicalBtn").disabled = !archived;
  }

  async function changeMedicalArchive(archived) {
    if (archived && !window.confirm("归档医疗会暂停按病例内容的提醒，但不会删除病例说明、饮食记录和风险复盘。确定归档吗？")) return;
    $("archiveMedicalBtn").disabled = true;
    $("restoreMedicalBtn").disabled = true;
    setMedicalStatus("medicalLifecycleStatus", archived ? "正在归档医疗…" : "正在恢复医疗…", "");
    try {
      const summary = await api(archived ? "/api/medical/archive" : "/api/medical/restore", { method: "POST" });
      renderMedicalReminder(summary);
      setMedicalStatus(
        "medicalLifecycleStatus",
        archived ? "已归档医疗，按病例的提醒已暂停；病例和历史记录都保留。" : "已恢复医疗，会按病例内容重新显示提醒。",
        "success",
      );
    } catch (error) {
      setMedicalStatus("medicalLifecycleStatus", error.message || "操作没有成功，请稍后再试。", "error");
      if (medicalReminderState.summary) renderMedicalReminder(medicalReminderState.summary);
    }
  }

  const casePhotoState = { previewUrl: "" };

  function showCaseManualFields(show) {
    $("caseManualFields").hidden = !show;
    const toggle = $("showManualCaseBtn");
    toggle.setAttribute("aria-expanded", show ? "true" : "false");
    toggle.textContent = show ? "收起手动填写" : "识别不清？手动填写病例";
  }

  function applyRecognizedCase(data) {
    const selected = new Set(Array.isArray(data.chronic_tags) ? data.chronic_tags : []);
    const box = $("chronicOptions");
    currentTags = Array.from(box.querySelectorAll("input"))
      .map((el) => el.value)
      .filter((tag) => selected.has(tag));
    box.querySelectorAll("input").forEach((el) => {
      el.checked = selected.has(el.value);
    });
    $("caseNotes").value = data.summary || "";
    showCaseManualFields(true);
    setMedicalStatus(
      "casePhotoStatus",
      data.notice || "识别完成，请核对下方内容后保存。",
      "success",
    );
  }

  async function extractCasePhoto() {
    const consent = $("casePhotoConsent");
    if (!consent.checked) {
      setMedicalStatus("casePhotoStatus", "请先勾选同意：病例照片会发送至第三方视觉模型处理。", "error");
      consent.focus();
      return;
    }
    const input = $("casePhoto");
    const file = input.files && input.files[0] ? input.files[0] : null;
    if (!file) {
      setMedicalStatus("casePhotoStatus", "请先拍照或选择一张病例照片。", "error");
      input.focus();
      return;
    }
    const button = $("caseExtractBtn");
    button.disabled = true;
    setMedicalStatus("casePhotoStatus", "正在识别病例，请稍等…", "");
    try {
      const form = new FormData();
      form.append("photo", file);
      form.append("consent", "true");
      const data = await api("/api/vision/medical-record", { method: "POST", body: form });
      if (!data.recognized) {
        showCaseManualFields(true);
        setMedicalStatus(
          "casePhotoStatus",
          data.notice || "没看清病例，请重拍或手动填写。",
          "error",
        );
        return;
      }
      applyRecognizedCase(data);
    } catch (error) {
      showCaseManualFields(true);
      setMedicalStatus(
        "casePhotoStatus",
        error.message || "识别失败，请稍后重试或手动填写病例。",
        "error",
      );
    } finally {
      button.disabled = false;
    }
  }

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
      label.append(input, document.createTextNode(tr(item.label)));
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
      list.appendChild(listItem(tr("{label}：{value} {unit}", { label: tr(label), value, unit: tr(unit) })));
    }
    if (!shown) {
      list.appendChild(listItem(enabled
        ? tr("当前标签没有额外数值上限，按通用饮食原则即可。")
        : tr("先勾选病例情况并保存，才会出现对应的每日上限。")));
    }
  }

  function renderAdvice(items) {
    const list = $("orderAdvice");
    clear(list);
    for (const text of items || []) list.appendChild(listItem(tr(text)));
  }

  function foodItem(food, isBlack) {
    const li = document.createElement("li");
    li.className = "sdd-food-item" + (isBlack ? " is-black" : "");
    li.tabIndex = 0;
    const name = document.createElement("strong");
    name.className = "sdd-food-name";
    name.textContent = food.name;
    const reason = document.createElement("span");
    reason.className = "sdd-food-reason";
    reason.textContent = food.reason || tr("暂无说明");
    li.append(name, reason);
    return li;
  }

  function conflictTexts(data) {
    const out = [];
    function push(item) {
      if (!item) return;
      if (typeof item === "string") {
        const text = item.trim();
        if (text) out.push(tr(text));
        return;
      }
      if (Array.isArray(item)) {
        item.forEach(push);
        return;
      }
      if (typeof item === "object") {
        const message = item.message || item.note || item.text;
        if (typeof message === "string" && message.trim()) {
          out.push(tr(message));
          return;
        }
        const name = item.name || item.food_name || item.food || "";
        const reason = item.reason || item.detail || item.conflict || "";
        const tags = Array.isArray(item.tags)
          ? item.tags.join(tr("、"))
          : (item.tag_labels || item.tags || "");
        if (name) {
          out.push(String(name) + (reason ? tr("：") + reason : tags ? tr("（{tags}）", { tags }) : ""));
          return;
        }
        const parts = Object.values(item).filter((value) => typeof value === "string" && value.trim());
        if (parts.length) out.push(parts.join(tr("：")));
      }
    }
    push(data.conflicts);
    push(data.conflict_notes);
    push(data.conflict_notice);
    push(data.conflict_message);
    return Array.from(new Set(out));
  }

  function renderRedBlack(data) {
    const box = $("redBlackLists");
    clear(box);
    if (!data || !data.enabled) {
      box.textContent = tr((data && data.message) || "先在病例录入里选择慢病情况，再查看红黑榜。");
      return;
    }
    const tagCount = Array.isArray(data.tags) ? data.tags.length : (data.lists || []).length;
    const conflicts = conflictTexts(data);
    if (tagCount > 1 || conflicts.length) {
      const note = document.createElement("div");
      note.className = "sdd-risk sdd-conflict-note";
      note.setAttribute("role", "note");
      const strong = document.createElement("strong");
      strong.textContent = tr("多病共存提示");
      const text = document.createElement("span");
      let message = tagCount > 1
        ? tr("你勾选了多个病例情况：任一情况需限制的食材已从所有红榜中移除，不会同时出现在红榜和黑榜。")
        : "";
      if (conflicts.length) {
        if (message) message += " ";
        message += tr("冲突食材：{items}", { items: conflicts.join(tr("；")) });
      }
      text.textContent = message;
      note.append(strong, document.createTextNode(" "), text);
      box.appendChild(note);
    }
    for (const group of data.lists || []) {
      const wrap = document.createElement("div");
      wrap.className = "sdd-tag-block";
      const heading = document.createElement("h3");
      heading.textContent = tr("{label} · 红黑榜", { label: tr(group.label) });
      const focus = document.createElement("p");
      focus.className = "field-hint";
      focus.textContent = tr(group.focus || "");
      wrap.append(heading, focus);
      const redTitle = document.createElement("p");
      redTitle.textContent = tr("红榜（相对更适合的常见食材）");
      wrap.appendChild(redTitle);
      const redList = document.createElement("ul");
      redList.className = "sdd-food-list";
      for (const red of group.red || []) redList.appendChild(foodItem(red, false));
      wrap.appendChild(redList);
      const blackTitle = document.createElement("p");
      blackTitle.textContent = tr("黑榜（需限制的常见食材）");
      wrap.appendChild(blackTitle);
      const blackList = document.createElement("ul");
      blackList.className = "sdd-food-list";
      for (const black of group.black || []) blackList.appendChild(foodItem(black, true));
      wrap.appendChild(blackList);
      box.appendChild(wrap);
    }
    const note = document.createElement("p");
    note.className = "field-hint";
    note.textContent = tr(data.note || "");
    box.appendChild(note);
  }

  function renderReview(review) {
    const summary = $("riskReviewSummary");
    clear(summary);
    const exceeded = review.exceeded_days || {};
    const entries = [
      [tr("添加糖超限"), tr("{days} 天", { days: exceeded.added_sugar_g || 0 })],
      [tr("钠超限"), tr("{days} 天", { days: exceeded.sodium_mg || 0 })],
      [tr("嘌呤超限"), tr("{days} 天", { days: exceeded.purine_mg || 0 })],
      [tr("脂肪超限"), tr("{days} 天", { days: exceeded.fat_g || 0 })],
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
    for (const text of review.advice || []) advice.appendChild(listItem(tr(text)));
    const wrap = $("riskReviewDays");
    clear(wrap);
    const rows = review.days || [];
    if (!rows.length) {
      wrap.textContent = tr("最近 7 天还没有饮食记录，无法复盘。");
      return;
    }
    const table = document.createElement("table");
    const head = document.createElement("thead");
    const hr = document.createElement("tr");
    for (const text of ["日期", "餐数", "热量 kcal", "蛋白质 g", "添加糖 g", "钠 mg", "嘌呤 mg（估算）", "脂肪 g", "超限项", "单餐风险提示"]) {
      const th = document.createElement("th");
      th.textContent = tr(text);
      hr.appendChild(th);
    }
    head.appendChild(hr);
    table.appendChild(head);
    const body = document.createElement("tbody");
    const names = { added_sugar_g: "添加糖", sodium_mg: "钠", purine_mg: "嘌呤", fat_g: "脂肪" };
    for (const row of rows) {
      const line = document.createElement("tr");
      const totals = row.totals || {};
      const values = [
        row.date, row.meal_count, totals.calories_kcal, totals.protein_g,
        totals.added_sugar_g, totals.sodium_mg, totals.purine_mg, totals.fat_g,
        (row.exceeded || []).map((key) => tr(names[key] || key)).join(tr("、")) || "—",
        String(row.warning_count || 0),
      ];
      for (const value of values) {
        const td = document.createElement("td");
        td.textContent = value === null || value === undefined ? "—" : String(value);
        line.appendChild(td);
      }
      body.appendChild(line);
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
      const [rules, redBlack, review, reminderSummary, medicalToday] = await Promise.all([
        api("/api/medical/rules"),
        api("/api/medical/red-black-list"),
        api("/api/medical/risk-review"),
        api("/api/medical/reminder"),
        api("/api/medical/today"),
      ]);
      currentTags = Array.isArray(rules.tags) ? rules.tags : [];
      $("caseNotes").value = rules.medical_notes || "";
      renderOptions(rules.options || []);
      renderLimits(rules.limits || {}, currentTags.length > 0);
      renderAdvice(rules.meal_order_advice || []);
      renderRedBlack(redBlack);
      renderReview(review);
      renderMedicalReminder(reminderSummary);
      renderMedicalToday(medicalToday);
      $("rulesDisclaimer").textContent = rules.disclaimer || "";
      $("rulesLoading").hidden = true;
      $("rulesPage").hidden = false;
    } catch (error) {
      $("rulesLoading").hidden = true;
      $("rulesPage").hidden = true;
      $("rulesErrorText").textContent = error.message || tr("加载失败，请稍后再试。");
      $("rulesError").hidden = false;
    } finally {
      retryLoading = false;
    }
  }

  $("saveTagsBtn").addEventListener("click", async () => {
    const box = $("chronicOptions");
    const tags = Array.from(box.querySelectorAll("input:checked")).map((el) => el.value);
    const caseNotes = $("caseNotes");
    box.querySelectorAll("input").forEach((el) => { el.disabled = true; });
    caseNotes.disabled = true;
    $("saveTagsBtn").disabled = true;
    setStatus(tr("正在保存…"), "");
    try {
      await api("/api/medical/chronic-tags", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tags, medical_notes: caseNotes.value }),
      });
      setStatus(tr("病例已保存。"), "success");
      await loadAll();
    } catch (error) {
      setStatus(error.message || tr("保存失败，请稍后再试。"), "error");
    } finally {
      $("saveTagsBtn").disabled = false;
      caseNotes.disabled = false;
      box.querySelectorAll("input").forEach((el) => { el.disabled = false; });
    }
  });
  $("rulesRetryBtn").addEventListener("click", loadAll);
  $("saveMedicalTodayBtn").addEventListener("click", saveMedicalToday);
  $("caseExtractBtn").addEventListener("click", extractCasePhoto);
  $("showManualCaseBtn").addEventListener("click", () => {
    if ($("caseManualFields").hidden) {
      showCaseManualFields(true);
      $("caseNotes").focus();
    } else {
      showCaseManualFields(false);
    }
  });
  $("casePhoto").addEventListener("change", () => {
    const input = $("casePhoto");
    const file = input.files && input.files[0] ? input.files[0] : null;
    if (casePhotoState.previewUrl) {
      URL.revokeObjectURL(casePhotoState.previewUrl);
      casePhotoState.previewUrl = "";
    }
    if (!file) {
      $("casePhotoPreview").hidden = true;
      return;
    }
    const allowed = ["image/jpeg", "image/png", "image/webp"];
    if ((file.type && !allowed.includes(file.type)) || file.size > 10 * 1024 * 1024) {
      input.value = "";
      $("casePhotoPreview").hidden = true;
      setMedicalStatus(
        "casePhotoStatus",
        file.size > 10 * 1024 * 1024
          ? "病例照片不能超过 10MB。"
          : "只支持 JPG、PNG 或 WebP 图片。",
        "error",
      );
      return;
    }
    casePhotoState.previewUrl = URL.createObjectURL(file);
    $("casePhotoImg").src = casePhotoState.previewUrl;
    $("casePhotoName").textContent = file.name;
    $("casePhotoPreview").hidden = false;
    setMedicalStatus("casePhotoStatus", "已选择照片，点「识别病例」。", "");
  });
  $("archiveMedicalBtn").addEventListener("click", () => changeMedicalArchive(true));
  $("restoreMedicalBtn").addEventListener("click", () => changeMedicalArchive(false));
  loadAll();
})();
