(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const dateInput = () => {
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
  };
  const MEAL_LABELS = { breakfast: "早餐", lunch: "午餐", dinner: "晚餐", snack: "加餐" };
  const dayButtons = Array.from(document.querySelectorAll("[data-day-type]"));
  const planButtons = [$("planRestBtn"), $("planTrainingBtn"), $("planWeekBtn")].filter(Boolean);
  const progressCard = $("sddProgressCard");
  const mealPlanCard = $("mealPlanCard");
  let dayType = "";
  let lastLoadedDayType = "";
  let lastProgress = null;
  let directionKnown = null;
  let reloadSeq = 0;
  let reloadController = null;
  let mealPlanSeq = 0;
  let mealPlanController = null;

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
    return tr("操作没有成功，请稍后再试。");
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
    if (response.status === 204) return null;
    if (!response.ok) throw new Error(await errorText(response));
    return response.json();
  }
  function setStatus(element, text, kind) {
    element.textContent = text || "";
    element.classList.toggle("is-error", kind === "error");
    element.classList.toggle("is-success", kind === "success");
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
    span.textContent = tr(label);
    card.append(strong, span);
    return card;
  }
  function bucketText(bucket) {
    if (!bucket) return "—";
    if (bucket.target === null || bucket.target === undefined) {
      return tr("{value}（无目标）", { value: fmt(bucket.consumed) });
    }
    return fmt(bucket.consumed) + " / " + fmt(bucket.target);
  }
  function intensityLabel(value) {
    return { low: tr("低"), medium: tr("中"), high: tr("高") }[value] || value;
  }
  function mealLabel(value) {
    return tr(MEAL_LABELS[value] || value || "");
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
      strong.textContent = flag.title || tr("饮食提醒");
      item.append(strong, document.createTextNode(flag.message || ""));
      warningBox.appendChild(item);
    }
    if (!(data.warnings || []).length) {
      const hint = document.createElement("p");
      hint.className = "field-hint";
      hint.textContent = tr("今天没有慢病上限提醒。");
      warningBox.appendChild(hint);
    }
    const balance = data.balance || {};
    $("sddBalance").textContent = tr("今日均衡度：{score} 分。{message}", {
      score: balance.score === undefined ? "—" : balance.score,
      message: balance.message || "",
    });
  }

  function inferFitness(data) {
    if (!data) return null;
    if (data.day_type === "training" || data.day_type === "rest") return true;
    if (data.day_type === "normal") return false;
    return null;
  }

  function applyDayTypeControls(data) {
    const inferred = inferFitness(data);
    if (inferred !== null) directionKnown = inferred;
    const known = directionKnown !== null;
    const fitness = directionKnown === true;
    for (const button of dayButtons) {
      const isTraining = button.dataset.dayType === "training";
      const active = fitness && (isTraining ? dayType === "training" : dayType !== "training");
      button.disabled = known ? !fitness : false;
      button.setAttribute("aria-pressed", active ? "true" : "false");
    }
    const hint = $("dayTypeHint");
    if (hint) hint.hidden = !known || fitness;
  }

  function updateDayTypePresentation(data) {
    applyDayTypeControls(data);
    if (!data) return;
    const status = $("sddProgressStatus");
    if (directionKnown === false) {
      setStatus(status, tr("训练日 / 休息日仅健身方向可选；当前方向按普通日目标显示。"), "");
    } else if (dayType === "training") {
      setStatus(status, tr("当前按「训练日」标准显示。"), "");
    } else if (data.day_type_label) {
      setStatus(status, tr("当前按「{label}」标准显示。", { label: tr(data.day_type_label) }), "");
    } else {
      setStatus(status, tr("当前按基础目标显示。"), "");
    }
  }

  async function loadDirection() {
    try {
      const data = await api("/api/profile");
      const direction = data && data.profile ? data.profile.direction : null;
      if (direction === "fitness") directionKnown = true;
      else if (typeof direction === "string") directionKnown = false;
      if (lastProgress) updateDayTypePresentation(lastProgress);
      else applyDayTypeControls(null);
    } catch (_error) { /* 进度接口自身也会返回 day_type，作为兜底 */ }
  }

  function workoutItem(item) {
    const li = document.createElement("li");
    li.className = "workout-item";
    const text = document.createElement("span");
    text.className = "workout-text";
    text.textContent = tr("{name} · {minutes} 分钟 · {calories} kcal（{intensity}）", {
      name: item.exercise_name,
      minutes: fmt(item.duration_minutes),
      calories: fmt(item.calories_burned),
      intensity: intensityLabel(item.intensity),
    });
    const actions = document.createElement("span");
    actions.className = "workout-actions";
    const del = document.createElement("button");
    del.type = "button";
    del.className = "ghost-button workout-delete";
    del.textContent = tr("删除");
    del.setAttribute("aria-label", tr("删除{name}的运动记录", { name: item.exercise_name }));
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "ghost-button workout-cancel";
    cancel.textContent = tr("取消");
    cancel.hidden = true;
    let confirming = false;

    function setConfirm(next) {
      confirming = next;
      del.textContent = next ? tr("确认删除") : tr("删除");
      del.classList.toggle("is-confirming", next);
      del.setAttribute(
        "aria-label",
        next
          ? tr("确认删除{name}的运动记录", { name: item.exercise_name })
          : tr("删除{name}的运动记录", { name: item.exercise_name }),
      );
      cancel.hidden = !next;
      if (next) {
        setStatus(
          $("workoutStatus"),
          tr("再次点击“确认删除”将永久移除这条运动记录；点“取消”可保留。"),
          "",
        );
        del.focus();
      } else {
        setStatus($("workoutStatus"), tr("已取消删除。"), "");
        del.focus();
      }
    }

    del.addEventListener("click", async () => {
      if (!confirming) {
        setConfirm(true);
        return;
      }
      del.disabled = true;
      cancel.disabled = true;
      del.textContent = tr("删除中…");
      setStatus($("workoutStatus"), tr("正在删除这条运动记录…"), "");
      try {
        await api("/api/fitness/workouts/" + encodeURIComponent(item.id), { method: "DELETE" });
        setStatus($("workoutStatus"), tr("已删除这条运动记录。"), "success");
        await reload();
      } catch (error) {
        del.disabled = false;
        cancel.disabled = false;
        del.textContent = tr("确认删除");
        setStatus($("workoutStatus"), error.message || tr("删除失败。"), "error");
      }
    });
    cancel.addEventListener("click", () => setConfirm(false));
    actions.append(del, cancel);
    li.append(text, actions);
    return li;
  }

  async function renderWorkouts(signal, requestId) {
    const list = $("workoutList");
    try {
      const data = await api("/api/fitness/workouts?date=" + encodeURIComponent(dateInput()), { signal });
      if (signal.aborted || requestId !== reloadSeq) return;
      list.textContent = "";
      for (const item of data.workouts || []) list.appendChild(workoutItem(item));
      if (!(data.workouts || []).length) {
        const li = document.createElement("li");
        li.textContent = tr("今天还没有运动消耗记录。");
        list.appendChild(li);
      }
      if (data.total_burned_kcal > 0) {
        const li = document.createElement("li");
        li.textContent = tr("今日运动合计 {calories} kcal，蛋白质额度约 +{protein} g。", {
          calories: fmt(data.total_burned_kcal),
          protein: fmt(data.protein_target_bonus_g),
        });
        list.appendChild(li);
      }
    } catch (error) {
      if (error && error.name === "AbortError") return;
      if (signal.aborted || requestId !== reloadSeq) return;
      setStatus($("workoutStatus"), error.message || tr("运动记录加载失败。"), "error");
    }
  }

  async function reload() {
    if (reloadController) reloadController.abort();
    const controller = new AbortController();
    reloadController = controller;
    const requestId = ++reloadSeq;
    if (progressCard) progressCard.setAttribute("aria-busy", "true");
    setStatus($("sddProgressStatus"), tr("正在更新今日数据…"), "");
    try {
      let url = "/api/fitness/progress?date=" + encodeURIComponent(dateInput());
      if (dayType) url += "&day_type=" + encodeURIComponent(dayType);
      const data = await api(url, { signal: controller.signal });
      if (requestId !== reloadSeq || controller.signal.aborted) return;
      lastLoadedDayType = dayType;
      lastProgress = data;
      renderProgress(data);
      updateDayTypePresentation(data);
      await renderWorkouts(controller.signal, requestId);
    } catch (error) {
      if (error && error.name === "AbortError") return;
      if (requestId !== reloadSeq || controller.signal.aborted) return;
      dayType = lastLoadedDayType;
      applyDayTypeControls(lastProgress);
      const suffix = $("sddMacros").childElementCount ? " " + tr("已保留上一次的数据。") : "";
      setStatus($("sddProgressStatus"), (error.message || tr("更细的今日数据加载失败。")) + suffix, "error");
    } finally {
      if (requestId === reloadSeq) {
        reloadController = null;
        if (progressCard) progressCard.setAttribute("aria-busy", "false");
      }
    }
  }

  document.querySelectorAll("[data-day-type]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (button.disabled) return;
      const next = button.dataset.dayType === "rest" ? "" : button.dataset.dayType;
      if (next === dayType) {
        applyDayTypeControls(lastProgress);
        return;
      }
      dayType = next;
      applyDayTypeControls(lastProgress);
      await reload();
    });
  });

  $("workoutForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = $("workoutName").value.trim();
    const minutes = Number($("workoutMinutes").value);
    const calRaw = $("workoutCalories").value.trim();
    if (!name) {
      setStatus($("workoutStatus"), tr("请填写运动名称。"), "error");
      $("workoutName").focus();
      return;
    }
    if (!(minutes > 0) && !calRaw) {
      setStatus($("workoutStatus"), tr("请填写时长，或者直接填消耗千卡。"), "error");
      return;
    }
    const submit = $("workoutSubmit");
    submit.disabled = true;
    submit.setAttribute("aria-busy", "true");
    setStatus($("workoutStatus"), tr("正在记录…"), "");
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
      await reload();
      setStatus(
        $("workoutStatus"),
        tr("已记录：{name} {calories} kcal；今日热量与蛋白质额度已上调（估算）。", {
          name: saved.exercise_name,
          calories: fmt(saved.calories_burned),
        }),
        "success",
      );
    } catch (error) {
      setStatus($("workoutStatus"), error.message || tr("记录失败，请稍后再试。"), "error");
    } finally {
      submit.disabled = false;
      submit.setAttribute("aria-busy", "false");
    }
  });

  function planMealList(meals) {
    const list = document.createElement("ul");
    list.className = "sdd-list";
    for (const meal of meals || []) {
      const li = document.createElement("li");
      const serving = meal.recipe_servings !== undefined
        ? " × " + fmt(meal.recipe_servings) + tr(" 份")
        : "";
      let text = tr("{slot}：{title}{servings}，{calories} kcal / 蛋白 {protein} g", {
        slot: tr(meal.slot_label || ""),
        title: meal.title || "",
        servings: serving,
        calories: fmt(meal.calories_kcal, 0),
        protein: fmt(meal.protein_g),
      });
      if (meal.carbs_g !== null && meal.carbs_g !== undefined) {
        text += " / " + tr("碳水 {value} g", { value: fmt(meal.carbs_g) });
      }
      if (meal.estimated_gi !== null && meal.estimated_gi !== undefined) {
        text += " / GI " + fmt(meal.estimated_gi, 0);
      }
      if (meal.estimated_gl !== null && meal.estimated_gl !== undefined) {
        text += " / GL " + fmt(meal.estimated_gl);
      }
      li.textContent = text + (meal.reason ? tr("。理由：{reason}", { reason: meal.reason }) : "");
      if (meal.chronic_flags && meal.chronic_flags.length) {
        const warn = document.createElement("span");
        warn.className = "sdd-risk";
        warn.dataset.level = "warning";
        warn.textContent = tr("慢病提醒：{flags}", {
          flags: meal.chronic_flags.map((flag) => flag.title || flag.code).join("；"),
        });
        li.appendChild(document.createElement("br"));
        li.appendChild(warn);
      }
      list.appendChild(li);
    }
    return list;
  }

  function planGlRuleNote(checks) {
    if (!checks || checks.meal_gl_guardrail_40 !== true) return null;
    const note = document.createElement("p");
    note.className = "sdd-plan-rule";
    note.textContent = tr("糖尿病餐单：每餐估算 GL 控制在 40 以内（份量护栏）；单餐 GL ≥ 20 会显示教育性提醒（常见高 GL 分级，不是临床上限）。「达标」仅指热量与宏量目标。");
    return note;
  }

  function planWarnings(warnings) {
    if (!Array.isArray(warnings) || !warnings.length) return null;
    const box = document.createElement("div");
    box.className = "sdd-risks";
    for (const warning of warnings) {
      const row = document.createElement("div");
      row.className = "sdd-risk";
      row.dataset.level = warning.level === "danger" ? "danger" : "warning";
      const title = document.createElement("strong");
      title.textContent = warning.title || warning.code || tr("餐单提醒");
      row.append(title, document.createTextNode(warning.message || ""));
      box.appendChild(row);
    }
    return box;
  }

  function renderMealPlan(data) {
    const box = $("mealPlanResult");
    box.textContent = "";
    if (data.scope === "week") {
      const days = data.days || [];
      const rule = days.some((day) => day.plan_checks && day.plan_checks.meal_gl_guardrail_40)
        ? planGlRuleNote({ meal_gl_guardrail_40: true })
        : null;
      if (rule) box.appendChild(rule);
      for (const day of days) {
        const heading = document.createElement("h3");
        heading.textContent = tr("{date} · {dayType} · 合计 {calories} kcal / 蛋白 {protein} g", {
          date: day.date,
          dayType: tr(day.day_type_label || ""),
          calories: fmt(day.totals.calories_kcal, 0),
          protein: fmt(day.totals.protein_g),
        });
        box.appendChild(heading);
        const warnings = planWarnings(day.health_warnings);
        if (warnings) box.appendChild(warnings);
        box.appendChild(planMealList(day.meals));
      }
      return;
    }
    const heading = document.createElement("h3");
    heading.textContent = tr("{label} · 合计 {calories} kcal / 蛋白 {protein} g", {
      label: tr(data.day_type_label || data.goal_label || "餐单"),
      calories: fmt(data.totals.calories_kcal, 0),
      protein: fmt(data.totals.protein_g),
    });
    box.appendChild(heading);
    const warnings = planWarnings(data.health_warnings);
    if (warnings) box.appendChild(warnings);
    const rule = planGlRuleNote(data.plan_checks);
    if (rule) box.appendChild(rule);
    box.appendChild(planMealList(data.meals));
  }

  function setMealPlanLoading(loading, trigger) {
    for (const button of planButtons) {
      button.disabled = loading;
      button.setAttribute("aria-busy", loading && button === trigger ? "true" : "false");
    }
    if (mealPlanCard) mealPlanCard.setAttribute("aria-busy", loading ? "true" : "false");
  }

  async function loadMealPlan(scope, selectedDayType, trigger) {
    if (mealPlanController) mealPlanController.abort();
    const controller = new AbortController();
    mealPlanController = controller;
    const requestId = ++mealPlanSeq;
    setMealPlanLoading(true, trigger);
    setStatus($("mealPlanStatus"), tr("正在更新餐单…"), "");
    let url = "/api/fitness/meal-plan?scope=" + encodeURIComponent(scope);
    if (selectedDayType) url += "&day_type=" + encodeURIComponent(selectedDayType);
    try {
      const data = await api(url, { signal: controller.signal });
      if (requestId !== mealPlanSeq || controller.signal.aborted) return;
      renderMealPlan(data);
      setStatus(
        $("mealPlanStatus"),
        data.scope === "week"
          ? tr("已生成 7 天参考食谱。")
          : tr("已生成{day}。营养为估算，请按实际情况确认。", {
            day: tr(data.day_type_label || "餐单"),
          }),
        "success",
      );
    } catch (error) {
      if (error && error.name === "AbortError") return;
      if (requestId !== mealPlanSeq || controller.signal.aborted) return;
      const hasOld = $("mealPlanResult").childElementCount > 0;
      const message = error.message || tr("暂时无法生成餐单，请先完善身体档案。");
      setStatus(
        $("mealPlanStatus"),
        message + (hasOld ? " " + tr("已保留上一次生成的餐单。") : ""),
        "error",
      );
    } finally {
      if (requestId === mealPlanSeq) {
        mealPlanController = null;
        setMealPlanLoading(false, null);
      }
    }
  }
  $("planRestBtn").addEventListener("click", () => loadMealPlan("day", "rest", $("planRestBtn")));
  $("planTrainingBtn").addEventListener("click", () => loadMealPlan("day", "training", $("planTrainingBtn")));
  $("planWeekBtn").addEventListener("click", () => loadMealPlan("week", null, $("planWeekBtn")));
  loadDirection();
  reload();
})();
