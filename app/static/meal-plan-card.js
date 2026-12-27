(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.FridgeChefMealPlanCard = factory();
  }
})(typeof window !== "undefined" ? window : this, function () {
  "use strict";

  var WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
  var MAIN_SLOTS = ["breakfast", "lunch", "dinner"];
  var SLOT_FALLBACK = { breakfast: "早餐", lunch: "午餐", dinner: "晚餐", snack: "加餐" };

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function numberOrNull(value) {
    if (value === null || value === undefined || value === "" || typeof value === "boolean") return null;
    var num = Number(value);
    return Number.isFinite(num) ? num : null;
  }

  function formatNumber(value, digits) {
    var num = numberOrNull(value);
    if (num === null) return "";
    var fixed = num.toFixed(digits === undefined ? 0 : digits);
    return fixed.replace(/\.0+$/, "").replace(/(\.[0-9]*[1-9])0+$/, "$1");
  }

  function parseDate(value) {
    var text = String(value || "");
    var match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
    if (!match) return null;
    return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  }

  function formatMonthDay(value) {
    var date = parseDate(value);
    if (!date) return "";
    return (date.getMonth() + 1) + "月" + date.getDate() + "日";
  }

  function formatShortDate(value) {
    var date = parseDate(value);
    if (!date) return "";
    return (date.getMonth() + 1) + "/" + date.getDate();
  }

  function formatRange(start, end) {
    var a = formatMonthDay(start);
    var b = formatMonthDay(end);
    if (a && b) return a + " – " + b;
    return a || b || "";
  }

  function weekdayOf(day, index) {
    if (day && day.weekday_label) return String(day.weekday_label);
    var date = parseDate(day && day.date);
    if (date) return WEEKDAYS[date.getDay()];
    return WEEKDAYS[index % 7];
  }

  function slotLabel(meal) {
    if (!meal) return "";
    return String(meal.slot_label || SLOT_FALLBACK[meal.slot] || meal.slot || "餐");
  }

  function mealView(meal) {
    if (!meal) return null;
    return {
      slot: String(meal.slot || ""),
      slotLabel: slotLabel(meal),
      recipeId: meal.recipe_id === undefined || meal.recipe_id === null ? null : String(meal.recipe_id),
      title: String(meal.title || "未命名菜品"),
      calories: formatNumber(meal.calories_kcal, 0),
      protein: formatNumber(meal.protein_g, 1),
      minutes: formatNumber(meal.time_minutes, 0),
      reason: String(meal.reason || ""),
      tags: Array.isArray(meal.tags) ? meal.tags.slice(0, 3) : [],
    };
  }

  function buildViewModel(plan) {
    if (!plan || typeof plan !== "object") return null;
    var scope = String(plan.scope || (plan.days ? "week" : "day"));
    var referenceNote = plan.reference_profile ? String(plan.reference_profile_note || "") : "";
    var warnings = Array.isArray(plan.warnings) ? plan.warnings : [];
    var disclaimer = String(plan.disclaimer || "");
    if (scope === "week") {
      var days = Array.isArray(plan.days) ? plan.days : [];
      if (!days.length) return null;
      var dayViews = [];
      for (var i = 0; i < days.length; i++) {
        var day = days[i] || {};
        var meals = Array.isArray(day.meals) ? day.meals.map(mealView).filter(Boolean) : [];
        var bySlot = { breakfast: [], lunch: [], dinner: [] };
        var extras = [];
        for (var m = 0; m < meals.length; m++) {
          var meal = meals[m];
          if (MAIN_SLOTS.indexOf(meal.slot) >= 0) bySlot[meal.slot].push(meal);
          else extras.push(meal);
        }
        dayViews.push({
          weekday: weekdayOf(day, i),
          date: String(day.date || ""),
          shortDate: formatShortDate(day.date),
          dayTypeLabel: String(day.day_type_label || ""),
          calories: formatNumber(day.totals && day.totals.calories_kcal, 0),
          protein: formatNumber(day.totals && day.totals.protein_g, 1),
          main: [bySlot.breakfast, bySlot.lunch, bySlot.dinner],
          extras: extras,
          warnings: Array.isArray(day.warnings) ? day.warnings : [],
          partial: Boolean(day.partial),
        });
      }
      var avg = plan.average_totals || {};
      var targets = plan.targets || {};
      var preferences = Array.isArray(plan.applied_preferences)
        ? plan.applied_preferences.map(String) : [];
      var chips = [days.length + " 天 · 每日三餐"];
      if (numberOrNull(plan.unique_recipe_count) !== null) {
        chips.push("共 " + formatNumber(plan.unique_recipe_count, 0) + " 种菜");
      }
      if (numberOrNull(avg.calories_kcal) !== null) {
        chips.push("日均约 " + formatNumber(avg.calories_kcal, 0) + " kcal");
      }
      if (numberOrNull(avg.protein_g) !== null) {
        chips.push("蛋白质约 " + formatNumber(avg.protein_g, 1) + " g/日");
      }
      if (numberOrNull(targets.calories_kcal) !== null && !plan.reference_profile) {
        chips.push("目标 " + formatNumber(targets.calories_kcal, 0) + " kcal");
      }
      if (preferences.length) chips.push("偏好：" + preferences.join(" · "));
      return {
        scope: "week",
        title: formatRange(plan.start_date, plan.end_date) || "一周餐单",
        kicker: "FRIDGECHEF · 一周餐单",
        chips: chips,
        days: dayViews,
        referenceNote: referenceNote,
        warnings: warnings,
        varietyNote: String(plan.variety_note || ""),
        note: String(plan.note || ""),
        disclaimer: disclaimer,
        emptyText: "未返回可展示的餐次",
        preferences: preferences,
      };
    }
    var singleMeals = Array.isArray(plan.meals) ? plan.meals.map(mealView).filter(Boolean) : [];
    if (!singleMeals.length) return null;
    var singleTotals = plan.totals || {};
    var singlePreferences = Array.isArray(plan.applied_preferences)
      ? plan.applied_preferences.map(String) : [];
    var singleChips = [];
    if (numberOrNull(singleTotals.calories_kcal) !== null) {
      singleChips.push("约 " + formatNumber(singleTotals.calories_kcal, 0) + " kcal");
    }
    if (numberOrNull(singleTotals.protein_g) !== null) {
      singleChips.push("蛋白质约 " + formatNumber(singleTotals.protein_g, 1) + " g");
    }
    return {
      scope: scope === "meal" ? "meal" : "day",
      title: scope === "meal" ? "单餐推荐" : "今日餐单",
      kicker: "FRIDGECHEF · 餐单",
      chips: singleChips,
      meals: singleMeals,
      referenceNote: referenceNote,
      warnings: warnings,
      advice: Array.isArray(plan.advice) ? plan.advice.map(String) : [],
      note: String(plan.note || ""),
      disclaimer: disclaimer,
      preferences: singlePreferences,
    };
  }

  function formatPlanText(plan) {
    var view = buildViewModel(plan);
    if (!view) return "";
    var lines = [];
    if (view.scope === "week") {
      lines.push("【一周餐单】" + view.title);
      for (var i = 0; i < view.days.length; i++) {
        var day = view.days[i];
        var items = [];
        for (var j = 0; j < day.main.length; j++) {
          var group = day.main[j];
          if (group && group.length) {
            var kcalSum = 0;
            var hasKcal = false;
            var names = [];
            for (var n = 0; n < group.length; n++) {
              names.push(group[n].title);
              var kcalValue = Number(group[n].calories);
              if (Number.isFinite(kcalValue)) {
                kcalSum += kcalValue;
                hasKcal = true;
              }
            }
            items.push(
              group[0].slotLabel + "：" + names.join(" + ")
              + (hasKcal && kcalSum > 0 ? "（约 " + Math.round(kcalSum) + " kcal）" : "")
            );
          }
        }
        var extraGroups = {};
        var extraOrder = [];
        for (var k = 0; k < day.extras.length; k++) {
          var extra = day.extras[k];
          if (!extraGroups[extra.slot]) {
            extraGroups[extra.slot] = [];
            extraOrder.push(extra.slot);
          }
          extraGroups[extra.slot].push(extra);
        }
        for (var e = 0; e < extraOrder.length; e++) {
          var groupItems = extraGroups[extraOrder[e]];
          items.push(groupItems[0].slotLabel + "：" + groupItems.map(function (x) { return x.title; }).join(" + "));
        }
        lines.push(day.weekday + (day.shortDate ? " " + day.shortDate : "") + "\n  " + items.join("\n  "));
      }
      lines.push("日均：" + view.chips.slice(1).join(" · "));
      if (view.referenceNote) lines.push(view.referenceNote);
      if (view.disclaimer) lines.push(view.disclaimer);
    } else {
      lines.push("【" + view.title + "】" + (view.chips.length ? view.chips.join(" · ") : ""));
      for (var s = 0; s < view.meals.length; s++) {
        var only = view.meals[s];
        lines.push(only.slotLabel + "：" + only.title + (only.calories ? "（约 " + only.calories + " kcal）" : ""));
      }
      if (view.referenceNote) lines.push(view.referenceNote);
      if (view.disclaimer) lines.push(view.disclaimer);
    }
    return lines.join("\n");
  }

  function mealCellContent(meal) {
    if (!meal) return null;
    var wrap = el("div", "mpc-dish");
    var name = el(meal.recipeId ? "a" : "div", "mpc-dish-name", meal.title);
    if (meal.recipeId) {
      name.setAttribute("href", "/ui/recipe/" + encodeURIComponent(meal.recipeId));
    }
    if (meal.reason) name.setAttribute("title", meal.reason);
    wrap.appendChild(name);
    var metaParts = [];
    if (meal.calories) metaParts.push("约 " + meal.calories + " kcal");
    if (meal.protein) metaParts.push("蛋白 " + meal.protein + " g");
    if (meal.minutes) metaParts.push(meal.minutes + " 分钟");
    if (metaParts.length) wrap.appendChild(el("div", "mpc-dish-meta", metaParts.join(" · ")));
    return wrap;
  }

  function mealListContent(meals) {
    if (!Array.isArray(meals) || !meals.length) return null;
    var list = el("div", "mpc-dish-list");
    for (var i = 0; i < meals.length; i++) {
      var content = mealCellContent(meals[i]);
      if (content) list.appendChild(content);
    }
    return list.childNodes.length ? list : null;
  }

  function buildShoppingDetails(shopping) {
    var details = el("details", "mpc-shopping");
    var need = numberOrNull(shopping.need_to_buy_count);
    var label = "采购清单 · " + (shopping.count || shopping.items.length) + " 项";
    if (need !== null) label += "（还需买 " + need + " 项）";
    details.appendChild(el("summary", "mpc-shopping-summary", label));
    var list = el("ul", "mpc-shopping-list");
    for (var i = 0; i < shopping.items.length; i++) {
      var item = shopping.items[i] || {};
      var amount = [item.amount, item.unit].filter(Boolean).join(" ");
      var text = String(item.name || "") + (amount ? " " + amount : "");
      var li = el("li", item.in_pantry ? "mpc-shopping-item is-home" : "mpc-shopping-item", text);
      if (item.in_pantry) li.setAttribute("title", "家里已有");
      list.appendChild(li);
    }
    details.appendChild(list);
    if (shopping.truncated) details.appendChild(el("p", "mpc-shopping-more", "仅展示前 " + shopping.items.length + " 项"));
    return details;
  }

  function appendShoppingPrompt(container, shopping) {
    if (!shopping || typeof shopping !== "object" || !Array.isArray(shopping.items) || !shopping.items.length) return;
    var prompt = el("div", "mpc-shopping-prompt");
    prompt.appendChild(el("span", "mpc-shopping-question", "需要我按这份餐单整理采购清单吗？"));
    var yes = el("button", "mpc-action mpc-shopping-yes", "需要，列出来");
    var no = el("button", "mpc-action mpc-shopping-no", "不用了");
    yes.setAttribute("type", "button");
    no.setAttribute("type", "button");
    prompt.appendChild(yes);
    prompt.appendChild(no);
    yes.addEventListener("click", function () {
      var details = buildShoppingDetails(shopping);
      details.open = true;
      prompt.parentNode.replaceChild(details, prompt);
    });
    no.addEventListener("click", function () {
      prompt.remove();
    });
    container.appendChild(prompt);
  }

  function buildCopyButton(text) {
    var button = el("button", "mpc-copy", "复制餐单");
    button.setAttribute("type", "button");
    button.setAttribute("aria-label", "复制一周餐单为文本");
    button.addEventListener("click", function () {
      var clipboard = typeof navigator !== "undefined" ? navigator.clipboard : null;
      if (!clipboard || typeof clipboard.writeText !== "function") {
        button.textContent = "当前浏览器不支持复制";
        return;
      }
      clipboard.writeText(text).then(function () {
        button.textContent = "已复制";
        window.setTimeout(function () { button.textContent = "复制餐单"; }, 1600);
      }).catch(function () {
        button.textContent = "复制失败";
      });
    });
    return button;
  }

  function csvEscape(value) {
    var text = value === undefined || value === null ? "" : String(value);
    return '"' + text.replace(/"/g, '""') + '"';
  }

  function buildCsvText(plan) {
    var view = buildViewModel(plan);
    if (!view) return "";
    var rows = [["日期", "星期", "餐次", "菜品", "热量(kcal)", "蛋白质(g)"]];
    function addMeals(date, weekday, meals) {
      for (var i = 0; i < meals.length; i++) {
        var meal = meals[i];
        rows.push([date || "", weekday || "", meal.slotLabel, meal.title, meal.calories, meal.protein]);
      }
    }
    if (view.scope === "week") {
      for (var d = 0; d < view.days.length; d++) {
        var day = view.days[d];
        var meals = [];
        for (var s = 0; s < day.main.length; s++) meals = meals.concat(day.main[s]);
        meals = meals.concat(day.extras);
        addMeals(day.date, day.weekday, meals);
      }
    } else {
      addMeals(plan.date || "", view.title, view.meals);
    }
    return "\ufeff" + rows.map(function (row) {
      return row.map(csvEscape).join(",");
    }).join("\r\n");
  }

  function buildExportButton(plan) {
    var button = el("button", "mpc-copy", "导出表格");
    button.setAttribute("type", "button");
    button.setAttribute("title", "下载可用 Excel/WPS 打开的 CSV 表格");
    button.setAttribute("aria-label", "导出餐单表格");
    button.addEventListener("click", function () {
      var csv = buildCsvText(plan);
      if (!csv) return;
      var start = plan && plan.start_date ? plan.start_date : "menu";
      var filename = "FridgeChef一周餐单_" + start + ".csv";
      var blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
      var url = URL.createObjectURL(blob);
      var link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
      button.textContent = "已导出";
      window.setTimeout(function () { button.textContent = "导出表格"; }, 1600);
    });
    return button;
  }

  function isoLocalDate(date) {
    function pad(value) { return (value < 10 ? "0" : "") + value; }
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate());
  }

  function nextMondayIso() {
    var today = new Date();
    var current = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    var offset = (current.getDay() + 6) % 7;
    current.setDate(current.getDate() - offset + 7);
    return isoLocalDate(current);
  }

  function buildActionPrompt(plan, kind) {
    var when = "一周";
    if (plan && plan.start_date && String(plan.start_date) >= nextMondayIso()) when = "下周";
    if (kind === "refresh") return "帮我换一批菜，重新规划" + when + "的三餐";
    var modifiers = {
      budget: "更省钱、食材家常",
      quick: "更快手、少花时间",
      light: "低卡清淡一点",
    };
    return "帮我重新规划" + when + "的三餐，要求" + (modifiers[kind] || "");
  }

  function appendActions(container, plan, options) {
    if (!options || typeof options.onAction !== "function") return;
    var wrap = el("div", "mpc-actions");
    wrap.appendChild(el("span", "mpc-actions-label", "想调整？"));
    var actions = [
      ["更省钱", "budget"],
      ["更快手", "quick"],
      ["低卡一点", "light"],
      ["换一批", "refresh"],
    ];
    for (var i = 0; i < actions.length; i++) {
      (function (label, kind) {
        var button = el("button", "mpc-action", label);
        button.setAttribute("type", "button");
        button.addEventListener("click", function () {
          options.onAction(buildActionPrompt(plan, kind));
        });
        wrap.appendChild(button);
      })(actions[i][0], actions[i][1]);
    }
    container.appendChild(wrap);
  }

  function appendWarnings(container, warnings) {
    if (!Array.isArray(warnings) || !warnings.length) return;
    var details = el("details", "mpc-warnings");
    details.appendChild(el("summary", "mpc-warnings-summary", "需要留意（" + warnings.length + "）"));
    var list = el("ul", "mpc-warnings-list");
    for (var i = 0; i < warnings.length; i++) {
      var item = warnings[i] || {};
      var li = el("li", "mpc-warning");
      var heading = String(item.title || "").trim();
      var message = String(item.message || "").trim();
      if (heading) li.appendChild(el("strong", "mpc-warning-title", heading + (message ? "：" : "")));
      if (message) li.appendChild(el("span", "mpc-warning-text", message));
      if (heading || message) list.appendChild(li);
    }
    if (list.childNodes.length) {
      details.appendChild(list);
      container.appendChild(details);
    }
  }

  function renderWeek(view, plan, options) {
    var card = el("article", "meal-plan-card");
    card.setAttribute("aria-label", "一周餐单");
    card.dataset.scope = "week";

    var head = el("header", "mpc-head");
    var top = el("div", "mpc-head-top");
    top.appendChild(el("div", "mpc-kicker", view.kicker));
    var headTools = el("div", "mpc-head-tools");
    headTools.appendChild(buildExportButton(plan));
    headTools.appendChild(buildCopyButton(formatPlanText(plan)));
    top.appendChild(headTools);
    head.appendChild(top);
    head.appendChild(el("h3", "mpc-title", view.title));
    if (view.chips.length) {
      var chips = el("div", "mpc-chips");
      for (var c = 0; c < view.chips.length; c++) chips.appendChild(el("span", "mpc-chip", view.chips[c]));
      head.appendChild(chips);
    }
    if (view.referenceNote) {
      head.appendChild(el("p", "mpc-reference-note", view.referenceNote));
    }
    appendActions(head, plan, options);
    card.appendChild(head);

    var table = el("div", "mpc-table");
    var thead = el("div", "mpc-tr mpc-thead");
    var columns = ["日期", "早餐", "午餐", "晚餐"];
    for (var h = 0; h < columns.length; h++) thead.appendChild(el("div", "mpc-th", columns[h]));
    table.appendChild(thead);

    for (var i = 0; i < view.days.length; i++) {
      var day = view.days[i];
      var row = el("div", "mpc-tr");
      var dayCell = el("div", "mpc-td mpc-day-cell");
      dayCell.setAttribute("data-label", "日期");
      dayCell.appendChild(el("div", "mpc-weekday", day.weekday));
      if (day.shortDate) dayCell.appendChild(el("div", "mpc-date", day.shortDate));
      if (day.dayTypeLabel && day.dayTypeLabel !== "普通日") dayCell.appendChild(el("div", "mpc-daytype", day.dayTypeLabel));
      if (day.calories) dayCell.appendChild(el("div", "mpc-daykcal", "约 " + day.calories + " kcal"));
      if (day.partial) dayCell.appendChild(el("div", "mpc-partial", "参考方案"));
      row.appendChild(dayCell);
      for (var s = 0; s < MAIN_SLOTS.length; s++) {
        var cell = el("div", "mpc-td mpc-meal-cell");
        cell.setAttribute("data-label", SLOT_FALLBACK[MAIN_SLOTS[s]]);
        var content = mealListContent(day.main[s]);
        if (content) cell.appendChild(content);
        else cell.appendChild(el("span", "mpc-empty", "—"));
        row.appendChild(cell);
      }
      table.appendChild(row);
      if (day.extras.length) {
        var extras = el("div", "mpc-extras");
        for (var e = 0; e < day.extras.length; e++) {
          var extra = day.extras[e];
          var line = el("div", "mpc-extra-line");
          line.appendChild(el("span", "mpc-extra-slot", extra.slotLabel + "："));
          var extraContent = mealCellContent(extra);
          if (extraContent) line.appendChild(extraContent);
          extras.appendChild(line);
        }
        table.appendChild(extras);
      }
    }
    card.appendChild(table);

    var foot = el("footer", "mpc-foot");
    appendWarnings(foot, view.warnings);
    appendShoppingPrompt(foot, plan.shopping);
    if (view.varietyNote) foot.appendChild(el("p", "mpc-variety", view.varietyNote));
    if (view.note) foot.appendChild(el("p", "mpc-note", view.note));
    if (view.disclaimer) foot.appendChild(el("p", "mpc-disclaimer", view.disclaimer));
    if (foot.childNodes.length) card.appendChild(foot);
    return card;
  }

  function renderSingle(view, plan, options) {
    var card = el("article", "meal-plan-card");
    card.setAttribute("aria-label", view.title);
    card.dataset.scope = view.scope;

    var head = el("header", "mpc-head");
    var top = el("div", "mpc-head-top");
    top.appendChild(el("div", "mpc-kicker", view.kicker));
    var headTools = el("div", "mpc-head-tools");
    headTools.appendChild(buildExportButton(plan));
    headTools.appendChild(buildCopyButton(formatPlanText(plan)));
    top.appendChild(headTools);
    head.appendChild(top);
    head.appendChild(el("h3", "mpc-title", view.title));
    if (view.chips.length) {
      var chips = el("div", "mpc-chips");
      for (var c = 0; c < view.chips.length; c++) chips.appendChild(el("span", "mpc-chip", view.chips[c]));
      head.appendChild(chips);
    }
    if (view.referenceNote) head.appendChild(el("p", "mpc-reference-note", view.referenceNote));
    appendActions(head, plan, options);
    card.appendChild(head);

    var list = el("div", "mpc-day-list");
    for (var i = 0; i < view.meals.length; i++) {
      var meal = view.meals[i];
      var row = el("div", "mpc-day-meal");
      row.appendChild(el("span", "mpc-slot-badge", meal.slotLabel));
      var content = mealCellContent(meal);
      if (content) row.appendChild(content);
      list.appendChild(row);
    }
    card.appendChild(list);

    var foot = el("footer", "mpc-foot");
    appendWarnings(foot, view.warnings);
    appendShoppingPrompt(foot, plan.shopping);
    if (view.advice && view.advice.length) {
      var adviceList = el("ul", "mpc-advice");
      for (var a = 0; a < view.advice.length; a++) adviceList.appendChild(el("li", null, view.advice[a]));
      foot.appendChild(adviceList);
    }
    if (view.disclaimer) foot.appendChild(el("p", "mpc-disclaimer", view.disclaimer));
    if (foot.childNodes.length) card.appendChild(foot);
    return card;
  }

  function render(plan, options) {
    if (typeof document === "undefined") return null;
    var view = buildViewModel(plan);
    if (!view) return null;
    return view.scope === "week" ? renderWeek(view, plan, options) : renderSingle(view, plan, options);
  }

  return {
    render: render,
    buildViewModel: buildViewModel,
    formatPlanText: formatPlanText,
    buildCsvText: buildCsvText,
  };
});
