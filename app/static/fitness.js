(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const WEEKDAY_LABELS = ["一", "二", "三", "四", "五", "六", "日"];

  const els = {
    loading: $("fitnessLoading"),
    error: $("fitnessError"),
    errorText: $("fitnessErrorText"),
    retry: $("fitnessRetryBtn"),
    page: $("fitnessPage"),
    date: $("fitnessDate"),
    heroStats: $("heroStats"),
    reminderBanner: $("reminderBanner"),
    reminderBannerText: $("reminderBannerText"),
    reminderBannerNext: $("reminderBannerNext"),
    selfCheckForm: $("selfCheckForm"),
    painCheck: $("painCheck"),
    planStatus: $("planStatus"),
    planTitle: $("todayWorkoutHeading"),
    tagline: $("planTagline"),
    planMeta: $("planMeta"),
    adaptation: $("adaptationReason"),
    checkinNote: $("todayCheckinNote"),
    planBlocks: $("planBlocks"),
    startBtn: $("startWorkoutBtn"),
    doneBtn: $("workoutDoneBtn"),
    restBtn: $("restDayBtn"),
    checkinStatus: $("checkinStatus"),
    safetyNotice: $("safetyNotice"),
    safetyStopIf: $("safetyStopIf"),
    safetyRules: $("safetyRules"),
    playerCard: $("playerCard"),
    playerExercise: $("playerExercise"),
    playerPhase: $("playerPhase"),
    playerTime: $("playerTime"),
    playerProgress: $("playerProgress"),
    playerNext: $("playerNext"),
    playerHowtoSummary: $("playerHowtoSummary"),
    playerHowtoBody: $("playerHowtoBody"),
    playerPauseBtn: $("playerPauseBtn"),
    playerSkipBtn: $("playerSkipBtn"),
    playerStopBtn: $("playerStopBtn"),
    playerCheckinBtn: $("playerCheckinBtn"),
    playerStatus: $("playerStatus"),
    habitSummary: $("habitSummary"),
    badgeList: $("badgeList"),
    calendarGrid: $("calendarGrid"),
    libraryFilters: $("libraryFilters"),
    libraryStatus: $("libraryStatus"),
    exerciseLibrary: $("exerciseLibrary"),
    lifecycleText: $("lifecycleText"),
    lifecycleStatus: $("lifecycleStatus"),
    archiveFitnessBtn: $("archiveFitnessBtn"),
    restoreFitnessBtn: $("restoreFitnessBtn"),
    reminderScopeHint: $("reminderScopeHint"),
    reminderForm: $("reminderForm"),
    reminderEnabled: $("reminderEnabled"),
    reminderTime: $("reminderTime"),
    weeklyGoal: $("weeklyGoal"),
    saveReminderBtn: $("saveReminderBtn"),
    reminderStatus: $("reminderStatus"),
  };

  const state = {
    today: null,
    library: null,
    libraryFilter: "全部",
    reminderDirty: false,
    player: null,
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

  async function api(path, options = {}) {
    let response;
    try {
      response = await fetch(path, { cache: "no-store", ...options });
    } catch (_error) {
      throw new Error("网络好像断开了一会儿，请稍后再试。");
    }
    let data = null;
    try {
      data = await response.json();
    } catch (_error) {
      data = null;
    }
    if (!response.ok) {
      throw new Error(readError(data, "请求没有成功，请稍后再试。"));
    }
    return data;
  }

  function setStatus(element, message, kind = "") {
    if (!element) return;
    element.textContent = message || "";
    element.classList.remove("is-error", "is-success");
    if (kind === "error") element.classList.add("is-error");
    if (kind === "success") element.classList.add("is-success");
  }

  function formatClock(totalSeconds) {
    const seconds = Math.max(0, Math.ceil(totalSeconds));
    const minutes = Math.floor(seconds / 60);
    return String(minutes).padStart(2, "0") + ":" + String(seconds % 60).padStart(2, "0");
  }

  function selectedValue(name, fallback) {
    const input = document.querySelector(`input[name="${name}"]:checked`);
    return input ? input.value : fallback;
  }

  function make(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function appendList(parent, tag, items) {
    const list = make(tag);
    for (const item of items || []) list.appendChild(make("li", "", item));
    parent.appendChild(list);
  }

  function currentQuery() {
    const params = new URLSearchParams({
      energy: selectedValue("energy", "ok"),
      minutes: selectedValue("minutes", "30"),
      soreness: selectedValue("soreness", "none"),
      pain: els.painCheck && els.painCheck.checked ? "true" : "false",
    });
    return params.toString();
  }

  function blockSeconds(block) {
    return (block.items || []).reduce(
      (sum, item) => sum + item.sets * (item.work_seconds + item.rest_seconds),
      0,
    );
  }

  function renderHeroStats(summary) {
    if (!summary) return;
    const stats = summary.stats || {};
    els.date.textContent = summary.date + " · 今天也只和昨天的自己比";
    els.heroStats.textContent = "";
    const items = [
      [String(stats.current_streak || 0) + " 天", "连续保持"],
      [String(stats.weekly_workouts || 0) + "/" + String(stats.weekly_goal || 3), "本周训练"],
      [String(stats.total_minutes || 0) + " 分钟", "累计训练"],
    ];
    for (const [value, label] of items) {
      const card = make("div", "fitness-stat");
      card.appendChild(make("strong", "", value));
      card.appendChild(make("span", "", label));
      els.heroStats.appendChild(card);
    }
  }

  function renderReminderBanner(summary) {
    const reminder = summary.reminder || {};
    if (!reminder.banner) {
      els.reminderBanner.hidden = true;
      return;
    }
    els.reminderBanner.hidden = false;
    els.reminderBannerText.textContent = reminder.message || "";
    const nextText = reminder.next_at ? "下一次提醒：" + reminder.next_at.replace("T", " ") + "（打开本页时显示）" : "当前是网页版：打开本页时显示提醒。";
    els.reminderBannerNext.textContent = nextText;
  }

  function renderHabit(summary) {
    const stats = summary.stats || {};
    const today = summary.today_checkin;
    let sentence = "今天还没打卡：完成一节训练，或主动安排恢复日，都算照顾自己。";
    if (today && today.kind === "workout") {
      sentence = "今天已打卡：" + today.workout_name + " · " + today.minutes + " 分钟。";
    } else if (today && today.kind === "rest") {
      sentence = "今天已记为主动恢复日，明天继续。";
    }
    els.habitSummary.textContent =
      sentence + " 本周训练 " + (stats.weekly_workouts || 0) + "/" + (stats.weekly_goal || 3) +
      " 次，累计 " + (stats.total_minutes || 0) + " 分钟，最长连续 " + (stats.longest_streak || 0) + " 天。";

    els.badgeList.textContent = "";
    for (const badge of summary.badges || []) {
      const chip = make(
        "span",
        "fitness-badge" + (badge.earned ? " is-earned" : ""),
        (badge.earned ? "✓ " : "○ ") + badge.label,
      );
      chip.title = badge.description;
      els.badgeList.appendChild(chip);
    }

    els.calendarGrid.textContent = "";
    for (const day of summary.calendar || []) {
      const cell = make("div", "fitness-day is-" + (day.status || "none") + (day.is_today ? " is-today" : ""));
      cell.setAttribute("role", "listitem");
      const weekday = "周" + (WEEKDAY_LABELS[Number(day.weekday) - 1] || "");
      const statusText = day.status === "workout" ? "训练打卡" : (day.status === "rest" ? "主动恢复日" : "未打卡");
      cell.title = day.label + " " + weekday + "：" + statusText + (day.minutes ? " " + day.minutes + " 分钟" : "");
      cell.setAttribute("aria-label", cell.title);
      cell.appendChild(make("span", "", day.label));
      cell.appendChild(make("strong", "", day.status === "workout" ? "✓" : (day.status === "rest" ? "休" : "·")));
      cell.appendChild(make("span", "", weekday));
      els.calendarGrid.appendChild(cell);
    }
  }

  function appendGuide(parent, exercise) {
    parent.textContent = "";
    if (exercise.summary) parent.appendChild(make("p", "", exercise.summary));
    parent.appendChild(make("h4", "", "做法"));
    const stepList = make("ol");
    for (const step of exercise.steps || []) stepList.appendChild(make("li", "", step));
    parent.appendChild(stepList);
    parent.appendChild(make("h4", "", "呼吸"));
    parent.appendChild(make("p", "", exercise.breathing || "保持自然呼吸，不要憋气。"));
    parent.appendChild(make("h4", "", "常见错误"));
    appendList(parent, "ul", exercise.mistakes || []);
    parent.appendChild(make("h4", "", "更轻松一点"));
    parent.appendChild(make("p", "", exercise.easier || "减少幅度或组数。"));
    parent.appendChild(make("h4", "", "想进阶一点"));
    parent.appendChild(make("p", "", exercise.harder || "先把动作做稳，再慢慢加量。"));
    parent.appendChild(make("h4", "", "安全提示"));
    parent.appendChild(make("p", "", exercise.safety || "出现疼痛、头晕或胸闷立即停止。"));
  }

  function renderPlan(data) {
    const plan = data.workout;
    const summary = data.summary || {};
    const checked = summary.today_checkin;

    els.planTitle.textContent = plan ? plan.name : "今天先休息";
    els.tagline.textContent = plan ? plan.tagline : "休息也是训练的一部分。";
    els.planMeta.textContent = "";
    if (plan) {
      els.planMeta.appendChild(make("span", "fitness-pill", "目标 " + (data.goal_label || "保持")));
      els.planMeta.appendChild(make("span", "fitness-pill", plan.total_minutes + " 分钟"));
      els.planMeta.appendChild(make("span", "fitness-pill", "强度 " + plan.intensity));
    }
    if (data.adapted) {
      els.planMeta.appendChild(make("span", "fitness-pill " + (plan ? "is-adapted" : "is-rest"), plan ? "已按状态降档" : "休息保护"));
    }
    els.adaptation.textContent = data.adaptation_reason || "";
    els.adaptation.classList.toggle("is-adapted", Boolean(data.adapted));

    if (checked && checked.kind === "workout") {
      els.checkinNote.textContent = "今天已打卡：" + checked.workout_name + " · " + checked.minutes + " 分钟。再练一次也只会更新同一天的记录。";
    } else if (checked && checked.kind === "rest") {
      els.checkinNote.textContent = "今天已记为主动恢复日：休息保护已生效，想练的话也可以改为训练打卡。";
    } else {
      els.checkinNote.textContent = "今天还没打卡：跟完一节课，或做完后直接点「已完成，直接打卡」，都算数。";
    }

    els.planBlocks.textContent = "";
    if (!plan) {
      const block = make("div", "fitness-block");
      block.appendChild(make("p", "", "先不训练，给身体一点恢复时间。可以轻轻活动、补水、早点休息。"));
      block.appendChild(make("p", "", "如果胸痛、眩晕、明显气短或疼痛持续或加重，请及时寻求医生帮助。"));
      els.planBlocks.appendChild(block);
    } else {
      for (const blockDef of plan.blocks || []) {
        const block = make("div", "fitness-block");
        const head = make("div", "fitness-block-head");
        head.appendChild(make("h3", "", blockDef.name));
        head.appendChild(make("span", "", Math.ceil(blockSeconds(blockDef) / 60) + " 分钟"));
        block.appendChild(head);
        for (const item of blockDef.items || []) {
          const details = make("details", "fitness-item");
          const summaryLine = make("summary");
          summaryLine.appendChild(make("span", "fitness-item-name", item.name));
          summaryLine.appendChild(make("span", "fitness-item-dose", item.prescription));
          details.appendChild(summaryLine);
          const body = make("div", "fitness-item-body");
          body.appendChild(make("p", "", item.focus + " · " + item.equipment));
          appendGuide(body, item);
          details.appendChild(body);
          block.appendChild(details);
        }
        els.planBlocks.appendChild(block);
      }
    }

    const safety = data.safety || {};
    els.safetyNotice.textContent = safety.notice || "";
    els.safetyStopIf.textContent = "";
    for (const line of safety.stop_if || []) els.safetyStopIf.appendChild(make("li", "", line));
    els.safetyRules.textContent = "";
    for (const line of safety.rules || []) els.safetyRules.appendChild(make("li", "", line));

    const isRestPlan = !plan;
    els.startBtn.disabled = isRestPlan;
    els.startBtn.textContent = checked && checked.kind === "workout" ? "再练一遍" : "开始跟练";
    if (isRestPlan) {
      els.startBtn.hidden = true;
      els.doneBtn.hidden = true;
    } else {
      els.startBtn.hidden = false;
      els.doneBtn.hidden = false;
      els.doneBtn.disabled = checked && checked.kind === "workout";
      els.doneBtn.textContent = checked && checked.kind === "workout" ? "今天已训练打卡 ✓" : "今天已完成，直接打卡";
    }
    if (checked && checked.kind === "workout") {
      els.restBtn.disabled = true;
      els.restBtn.textContent = "今天已训练打卡";
      els.restBtn.classList.remove("primary-button");
      els.restBtn.classList.add("ghost-button");
    } else if (checked && checked.kind === "rest") {
      els.restBtn.disabled = true;
      els.restBtn.textContent = "今天已记为恢复日 ✓";
      els.restBtn.classList.remove("primary-button");
      els.restBtn.classList.add("ghost-button");
    } else if (isRestPlan) {
      els.restBtn.disabled = false;
      els.restBtn.textContent = "按恢复日打卡";
      els.restBtn.classList.remove("ghost-button");
      els.restBtn.classList.add("primary-button");
    } else {
      els.restBtn.disabled = false;
      els.restBtn.textContent = "今天安排恢复日";
      els.restBtn.classList.remove("primary-button");
      els.restBtn.classList.add("ghost-button");
    }
  }

  function syncReminderInputs() {
    const enabled = Boolean(els.reminderEnabled.checked);
    const lifecycle = (state.today && state.today.summary && state.today.summary.lifecycle) || {};
    const allowed = lifecycle.in_fitness !== false;
    els.reminderEnabled.disabled = !allowed;
    els.reminderTime.disabled = !allowed || !enabled;
    els.weeklyGoal.disabled = !allowed;
    els.saveReminderBtn.disabled = !allowed;
    for (const box of document.querySelectorAll('input[name="reminderDay"]')) {
      box.disabled = !allowed || !enabled;
    }
  }

  function renderLifecycle(summary) {
    const lifecycle = summary.lifecycle || {};
    const archived = Boolean(lifecycle.archived);
    const inFitness = Boolean(lifecycle.in_fitness);
    let text;
    let hint;
    if (archived) {
      let when = "";
      if (lifecycle.archived_at) {
        const stamp = new Date(lifecycle.archived_at);
        if (!Number.isNaN(stamp.getTime())) {
          when = stamp.toLocaleString("zh-CN", {
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
            hour12: false,
          }).replace(/\//g, "-");
        }
      }
      text = "健身已归档" + (when ? "（" + when + "）" : "") + "：提醒已关闭，不会再提醒你；历史训练、打卡和徽章都保留。想继续时点「恢复健身」，恢复后提醒仍是关闭的，需要你重新勾选开启。";
      hint = "健身已归档：提醒已关闭。恢复健身后，再按需开启提醒。";
    } else if (!inFitness) {
      text = "当前不在健身模式：训练提醒不会在这里或任何其他页面出现。切到健身方向后，只有你主动开启提醒才会提醒。";
      hint = "当前不在健身模式：提醒已暂停，不会发送。";
    } else {
      text = "当前在健身模式。提醒默认关闭，只有你勾选并保存开启后，才会在「今天练什么」这一页出现到点或漏练提示；其他模式和其他页面不会出现健身提醒。";
      hint = "提醒默认关闭；只有你主动开启后，才只在健身页提醒。";
    }
    els.lifecycleText.textContent = text;
    els.reminderScopeHint.textContent = hint;
    els.archiveFitnessBtn.hidden = !inFitness || archived;
    els.restoreFitnessBtn.hidden = !archived;
    els.archiveFitnessBtn.disabled = archived;
    els.restoreFitnessBtn.disabled = !archived;
  }

  function populateReminderForm(prefs) {
    if (!prefs) return;
    els.reminderEnabled.checked = Boolean(prefs.reminder_enabled);
    els.reminderTime.value = prefs.reminder_time || "19:30";
    els.weeklyGoal.value = String(prefs.weekly_goal || 3);
    const days = new Set((prefs.reminder_days || []).map(Number));
    for (const box of document.querySelectorAll('input[name="reminderDay"]')) {
      box.checked = days.has(Number(box.value));
    }
    syncReminderInputs();
  }

  function renderSummary(summary) {
    renderHeroStats(summary);
    renderReminderBanner(summary);
    renderHabit(summary);
    renderLifecycle(summary);
    if (!state.reminderDirty) populateReminderForm(summary.preferences);
    syncReminderInputs();
  }

  function renderLibraryFilters() {
    const categories = ["全部"].concat((state.library && state.library.categories) || []);
    els.libraryFilters.textContent = "";
    for (const category of categories) {
      const button = make("button", "", category);
      button.type = "button";
      button.setAttribute("aria-pressed", category === state.libraryFilter ? "true" : "false");
      button.addEventListener("click", () => {
        state.libraryFilter = category;
        renderLibraryFilters();
        renderLibrary();
      });
      els.libraryFilters.appendChild(button);
    }
  }

  function renderLibrary() {
    if (!state.library) return;
    const all = state.library.exercises || [];
    const rows = state.libraryFilter === "全部" ? all : all.filter((item) => item.category === state.libraryFilter);
    els.libraryStatus.textContent = "共显示 " + rows.length + " 个动作 · 完整动作库 " + all.length + " 个。文字示范为课程参考，有伤病请先问医生或教练。";
    els.exerciseLibrary.textContent = "";
    for (const exercise of rows) {
      const details = make("details", "library-item");
      const summaryLine = make("summary");
      summaryLine.appendChild(make("strong", "", exercise.name));
      summaryLine.appendChild(make("span", "library-tag", exercise.category));
      summaryLine.appendChild(make("span", "fitness-meta", exercise.focus + " · " + exercise.level + " · " + exercise.equipment));
      details.appendChild(summaryLine);
      const body = make("div", "library-item-body");
      appendGuide(body, exercise);
      details.appendChild(body);
      els.exerciseLibrary.appendChild(details);
    }
  }

  function stopPlayer() {
    if (state.player && state.player.timerId) clearInterval(state.player.timerId);
    state.player = null;
    els.playerCard.hidden = true;
    els.playerPauseBtn.disabled = false;
    els.playerSkipBtn.disabled = false;
    els.playerCheckinBtn.hidden = true;
    els.playerTime.textContent = "00:00";
    els.playerProgress.value = 0;
    setStatus(els.playerStatus, "");
  }

  function flattenPlan(plan) {
    const segments = [];
    for (const block of plan.blocks || []) {
      for (const item of block.items || []) {
        for (let setIndex = 1; setIndex <= item.sets; setIndex += 1) {
          segments.push({
            type: "work",
            exercise: item,
            blockName: block.name,
            setIndex,
            seconds: item.work_seconds,
          });
          if (item.rest_seconds > 0) {
            segments.push({ type: "rest", seconds: item.rest_seconds });
          }
        }
      }
    }
    return segments;
  }

  function renderPlayerClock() {
    const player = state.player;
    if (!player) return;
    const current = player.segments[player.index];
    if (!current) return;
    els.playerTime.textContent = formatClock(player.remaining);
    els.playerProgress.value = Math.max(0, Math.min(100, (player.elapsed / player.totalSeconds) * 100));
  }

  function renderPlayerSegment() {
    const player = state.player;
    if (!player) return;
    const current = player.segments[player.index];
    if (!current) return;
    if (current.type === "rest") {
      els.playerExercise.textContent = "组间休息";
      els.playerPhase.textContent = "慢呼吸，肩膀放松 · " + current.seconds + " 秒";
      els.playerHowtoSummary.textContent = "休息时做点什么";
      els.playerHowtoBody.textContent = "";
      els.playerHowtoBody.appendChild(make("p", "", "把呼吸放慢，喝一小口水（如果身边有）。不要憋气，也不要用休息时间硬撑下一组。"));
    } else {
      const item = current.exercise;
      els.playerExercise.textContent = item.name;
      els.playerPhase.textContent = current.blockName + " · 第 " + current.setIndex + "/" + item.sets + " 组 · " + item.work_seconds + " 秒";
      els.playerHowtoSummary.textContent = item.name + " · 动作说明";
      appendGuide(els.playerHowtoBody, item);
    }
    let next = null;
    for (let i = player.index + 1; i < player.segments.length; i += 1) {
      if (player.segments[i].type === "work") {
        next = player.segments[i];
        break;
      }
    }
    const following = player.segments[player.index + 1];
    if (current.type === "work" && following && following.type === "rest") {
      els.playerNext.textContent = "接下来：休息 " + following.seconds + " 秒" + (next ? "，然后继续 " + next.exercise.name : "，这节快结束了");
    } else if (next) {
      els.playerNext.textContent = "接下来：" + next.exercise.name;
    } else {
      els.playerNext.textContent = "这是最后一个动作，做完记得打卡。";
    }
    renderPlayerClock();
  }

  function playerFinished() {
    const player = state.player;
    if (!player) return;
    if (player.timerId) clearInterval(player.timerId);
    player.timerId = null;
    player.finished = true;
    player.elapsed = player.totalSeconds;
    player.remaining = 0;
    els.playerTime.textContent = "00:00";
    els.playerProgress.value = 100;
    els.playerExercise.textContent = "跟练结束";
    els.playerPhase.textContent = "今天动过了，做得不错。";
    els.playerNext.textContent = "";
    els.playerHowtoSummary.textContent = "现在可以打卡";
    els.playerHowtoBody.textContent = "";
    els.playerHowtoBody.appendChild(make("p", "", "点「完成并打卡」，今天就算来过。哪怕中间跳过了几组也没关系，开始了就比昨天多一步。"));
    els.playerPauseBtn.disabled = true;
    els.playerSkipBtn.disabled = true;
    els.playerCheckinBtn.hidden = false;
    setStatus(els.playerStatus, "跟练完成！点「完成并打卡」记下今天。", "success");
  }

  function advancePlayer() {
    const player = state.player;
    if (!player) return;
    player.index += 1;
    if (player.index >= player.segments.length) {
      playerFinished();
      return;
    }
    player.remaining = player.segments[player.index].seconds;
    if (navigator.vibrate) {
      try { navigator.vibrate(80); } catch (_error) { /* 可忽略 */ }
    }
    renderPlayerSegment();
  }

  function tickPlayer() {
    const player = state.player;
    if (!player || player.paused || player.finished) return;
    const now = performance.now();
    const delta = (now - player.lastTick) / 1000;
    player.lastTick = now;
    player.remaining -= delta;
    player.elapsed += delta;
    if (player.remaining <= 0) {
      advancePlayer();
      return;
    }
    renderPlayerClock();
  }

  function startPlayer() {
    if (!state.today || !state.today.workout) return;
    stopPlayer();
    const plan = state.today.workout;
    const segments = flattenPlan(plan);
    if (!segments.length) return;
    state.player = {
      segments,
      index: 0,
      remaining: segments[0].seconds,
      elapsed: 0,
      totalSeconds: plan.total_seconds,
      paused: false,
      finished: false,
      lastTick: performance.now(),
      timerId: null,
    };
    els.playerCard.hidden = false;
    els.playerPauseBtn.disabled = false;
    els.playerSkipBtn.disabled = false;
    els.playerPauseBtn.textContent = "暂停";
    els.playerCheckinBtn.hidden = true;
    setStatus(els.playerStatus, "开始啦。跟着倒计时做，不舒服就点结束或停下来休息。");
    renderPlayerSegment();
    state.player.timerId = setInterval(tickPlayer, 250);
    els.playerCard.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function togglePlayerPause() {
    const player = state.player;
    if (!player || player.finished) return;
    player.paused = !player.paused;
    player.lastTick = performance.now();
    els.playerPauseBtn.textContent = player.paused ? "继续" : "暂停";
    setStatus(els.playerStatus, player.paused ? "已暂停，休息一下再继续。" : "继续跟练，保持呼吸。");
  }

  async function submitCheckin(kind) {
    if (!state.today) return;
    const summary = state.today.summary || {};
    if (kind === "rest") {
      if (summary.today_checkin && summary.today_checkin.kind === "workout") return;
    }
    if (kind === "workout" && !state.today.workout) return;
    const selfCheck = state.today.self_check || {};
    let payload;
    if (kind === "workout") {
      payload = {
        kind: "workout",
        workout_id: state.today.workout.id,
        minutes: state.today.workout.total_minutes,
        energy_before: selfCheck.energy || "ok",
        soreness_before: selfCheck.soreness || "none",
        completed_items: [],
      };
    } else {
      payload = {
        kind: "rest",
        minutes: 0,
        energy_before: selfCheck.energy || "ok",
        soreness_before: selfCheck.soreness || "none",
      };
    }
    els.startBtn.disabled = true;
    els.doneBtn.disabled = true;
    els.restBtn.disabled = true;
    els.playerCheckinBtn.disabled = true;
    try {
      const result = await api("/api/fitness/coach/checkins", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (kind === "workout") stopPlayer();
      state.today.summary = result.summary;
      renderSummary(result.summary);
      renderPlan(state.today);
      setStatus(
        els.checkinStatus,
        kind === "workout" ? "打卡成功：今天的训练记下了。" : "已记为主动恢复日：今天也算保持习惯。",
        "success",
      );
    } catch (error) {
      setStatus(els.checkinStatus, error.message || "打卡没有成功，请稍后再试。", "error");
      renderPlan(state.today);
    } finally {
      els.playerCheckinBtn.disabled = false;
    }
  }

  async function saveReminderPreferences(event) {
    event.preventDefault();
    const enabled = Boolean(els.reminderEnabled.checked);
    const days = Array.from(document.querySelectorAll('input[name="reminderDay"]:checked')).map((box) => Number(box.value));
    const lifecycle = (state.today && state.today.summary && state.today.summary.lifecycle) || {};
    if (!lifecycle.in_fitness) {
      const message = lifecycle.archived
        ? "健身已归档，先恢复健身才能开启提醒。"
        : "当前不在健身模式，切到健身后才能开启提醒。";
      setStatus(els.reminderStatus, message, "error");
      return;
    }
    if (enabled && !days.length) {
      setStatus(els.reminderStatus, "开启提醒时，至少选一天。", "error");
      return;
    }
    els.saveReminderBtn.disabled = true;
    setStatus(els.reminderStatus, "正在保存…");
    try {
      const payload = {
        reminder_enabled: enabled,
        reminder_time: els.reminderTime.value || "19:30",
        reminder_days: days.length ? days : [1, 3, 5],
        weekly_goal: Number(els.weeklyGoal.value) || 3,
      };
      const saved = await api("/api/fitness/coach/preferences", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      state.reminderDirty = false;
      const fresh = await api("/api/fitness/coach/summary");
      state.today.summary = fresh;
      renderSummary(fresh);
      renderPlan(state.today);
      setStatus(els.reminderStatus, "已保存。到点时打开本页会看到提醒（网页版不推送系统通知）。", "success");
      return saved;
    } catch (error) {
      setStatus(els.reminderStatus, error.message || "提醒没有保存成功，请稍后再试。", "error");
      renderSummary(state.today.summary);
    } finally {
      els.saveReminderBtn.disabled = false;
    }
  }

  async function changeFitnessArchive(archived) {
    if (archived && !window.confirm("归档健身会立即关闭训练提醒，但不会删除历史训练和打卡。确定归档吗？")) return;
    els.archiveFitnessBtn.disabled = true;
    els.restoreFitnessBtn.disabled = true;
    setStatus(els.lifecycleStatus, archived ? "正在归档健身…" : "正在恢复健身…");
    try {
      const result = await api("/api/fitness/coach/" + (archived ? "archive" : "restore"), { method: "POST" });
      state.reminderDirty = false;
      state.today.summary = result.summary;
      renderSummary(result.summary);
      renderPlan(state.today);
      setStatus(
        els.lifecycleStatus,
        archived
          ? "已归档健身，训练提醒已关闭；历史训练和打卡都保留。"
          : "已恢复健身。提醒仍是关闭的，需要你重新勾选开启。",
        "success",
      );
    } catch (error) {
      setStatus(els.lifecycleStatus, error.message || "操作没有成功，请稍后再试。", "error");
      renderLifecycle(state.today.summary || {});
    }
  }

  async function loadToday(message) {
    if (message) setStatus(els.planStatus, "正在按你的状态排今天的课…");
    const data = await api("/api/fitness/coach/today?" + currentQuery());
    state.today = data;
    renderSummary(data.summary);
    renderPlan(data);
    if (message) setStatus(els.planStatus, message, "success");
  }

  async function init() {
    els.error.hidden = true;
    els.loading.hidden = false;
    setStatus(els.loading, "正在准备今天的训练…");
    try {
      const [today, library] = await Promise.all([
        api("/api/fitness/coach/today?" + currentQuery()),
        api("/api/fitness/coach/exercises"),
      ]);
      state.today = today;
      state.library = library;
      els.page.hidden = false;
      els.loading.hidden = true;
      renderSummary(today.summary);
      renderPlan(today);
      renderLibraryFilters();
      renderLibrary();
    } catch (error) {
      els.page.hidden = true;
      els.loading.hidden = true;
      els.error.hidden = false;
      els.errorText.textContent = error.message || "今天的训练没有加载出来，请稍后重试。如果一直失败，先重新登录。";
    }
  }

  if (els.selfCheckForm) {
    els.selfCheckForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      stopPlayer();
      setStatus(els.checkinStatus, "");
      try {
        await loadToday("已按你的状态排好今天的课。");
      } catch (error) {
        setStatus(els.planStatus, error.message || "排课没有成功，请稍后再试。", "error");
      }
    });
    for (const input of els.selfCheckForm.querySelectorAll('input[type="radio"]')) {
      input.addEventListener("change", () => setStatus(els.planStatus, "状态改了，点按钮重排今天的课。"));
    }
    els.painCheck.addEventListener("change", () => setStatus(els.planStatus, "状态改了，点按钮重排今天的课。"));
  }
  if (els.startBtn) els.startBtn.addEventListener("click", startPlayer);
  if (els.doneBtn) els.doneBtn.addEventListener("click", () => submitCheckin("workout"));
  if (els.restBtn) els.restBtn.addEventListener("click", () => submitCheckin("rest"));
  if (els.playerPauseBtn) els.playerPauseBtn.addEventListener("click", togglePlayerPause);
  if (els.playerSkipBtn) els.playerSkipBtn.addEventListener("click", () => { if (state.player) advancePlayer(); });
  if (els.playerStopBtn) els.playerStopBtn.addEventListener("click", () => { stopPlayer(); setStatus(els.checkinStatus, "已结束跟练。准备好了随时可以再来。"); });
  if (els.playerCheckinBtn) els.playerCheckinBtn.addEventListener("click", () => submitCheckin("workout"));
  if (els.archiveFitnessBtn) els.archiveFitnessBtn.addEventListener("click", () => changeFitnessArchive(true));
  if (els.restoreFitnessBtn) els.restoreFitnessBtn.addEventListener("click", () => changeFitnessArchive(false));
  if (els.reminderForm) {
    els.reminderForm.addEventListener("submit", saveReminderPreferences);
    els.reminderForm.addEventListener("input", () => {
      state.reminderDirty = true;
      setStatus(els.reminderStatus, "有改动还没保存。");
    });
    els.reminderEnabled.addEventListener("change", syncReminderInputs);
  }
  if (els.retry) els.retry.addEventListener("click", init);

  void init();
})();
