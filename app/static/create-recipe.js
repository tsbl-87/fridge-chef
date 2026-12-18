(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const TOKEN_KEY = "fridgechef_token";
  const token = localStorage.getItem(TOKEN_KEY) || "";

  const loading = $("createLoading");
  const errorBox = $("createError");
  const errorText = $("createErrorText");
  const workspace = $("createWorkspace");
  const pantryList = $("pantryList");
  const pantryEmpty = $("pantryEmpty");
  const ingredientForm = $("ingredientForm");
  const extraIngredients = $("extraIngredients");
  const goalSelect = $("goalSelect");
  const servingsInput = $("servingsInput");
  const cuisineInput = $("cuisineInput");
  const generateBtn = $("generateBtn");
  const generateStatus = $("generateStatus");
  const previewEmpty = $("previewEmpty");
  const recipeEditor = $("recipeEditor");
  const draftForm = $("draftForm");
  const draftTitle = $("draftTitle");
  const draftDescription = $("draftDescription");
  const draftTime = $("draftTime");
  const draftDifficulty = $("draftDifficulty");
  const draftServings = $("draftServings");
  const draftCalories = $("draftCalories");
  const draftProtein = $("draftProtein");
  const draftCarbs = $("draftCarbs");
  const draftFat = $("draftFat");
  const draftPersonalization = $("draftPersonalization");
  const draftNutritionNotes = $("draftNutritionNotes");
  const draftReferences = $("draftReferences");
  const draftResearchNote = $("draftResearchNote");
  const draftReferenceList = $("draftReferenceList");
  const ingredientRows = $("ingredientRows");
  const stepRows = $("stepRows");
  const addIngredientBtn = $("addIngredientBtn");
  const addStepBtn = $("addStepBtn");
  const saveBtn = $("saveBtn");
  const saveStatus = $("saveStatus");
  const savedActions = $("savedActions");
  const savedViewLink = $("savedViewLink");
  const retryBtn = $("createRetryBtn");

  const state = {
    draft: null,
    savedId: null,
    pantry: [],
  };
  let stepSequence = 0;

  function readError(data, fallback) {
    if (!data) return fallback;
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) {
      return data.detail.map((item) => item.msg || String(item)).join("；");
    }
    if (typeof data.message === "string") return data.message;
    return fallback;
  }

  function setStatus(element, message, kind) {
    element.textContent = message || "";
    element.classList.toggle("is-error", kind === "error");
    element.classList.toggle("is-success", kind === "success");
  }

  function showError(message) {
    loading.hidden = true;
    workspace.hidden = true;
    errorText.textContent = message;
    errorBox.hidden = false;
  }

  async function api(path, options = {}) {
    const headers = new Headers(options.headers || {});
    if (token) headers.set("Authorization", "Bearer " + token);
    if (options.body) headers.set("Content-Type", "application/json");
    let response;
    try {
      response = await fetch(path, { ...options, headers });
    } catch (_error) {
      throw new Error("网络开小差了，稍后再试。");
    }
    if (response.status === 401) {
      throw new Error("登录已过期，请返回聊天页重新登录。");
    }
    if (response.status === 204) return null;
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      throw new Error(readError(data, "操作没有成功，请稍后再试。"));
    }
    return data;
  }

  function renderPantry() {
    pantryList.textContent = "";
    const items = Array.isArray(state.pantry) ? state.pantry : [];
    pantryEmpty.hidden = items.length > 0;
    for (const item of items) {
      const name = String(item.name || "").trim();
      if (!name) continue;
      const label = document.createElement("label");
      label.className = "pantry-pick";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.name = "pantry";
      checkbox.value = name;
      checkbox.id = "pantry-" + String(item.id);
      const text = document.createElement("span");
      text.textContent = name;
      label.append(checkbox, text);
      pantryList.appendChild(label);
    }
  }

  function parseExtraIngredients(value) {
    const seen = new Set();
    const names = [];
    for (const part of String(value || "").split(/[,，、;；\n]+/)) {
      const name = part.trim();
      if (name && !seen.has(name)) {
        seen.add(name);
        names.push(name);
      }
    }
    return names;
  }

  function checkedPantry() {
    return Array.from(pantryList.querySelectorAll('input[type="checkbox"]:checked'))
      .map((item) => item.value)
      .filter(Boolean);
  }

  function makeIngredientRow(ingredient) {
    const row = document.createElement("div");
    row.className = "ingredient-edit-row";
    row.dataset.ingredientRow = "";

    const name = document.createElement("input");
    name.type = "text";
    name.className = "ingredient-name";
    name.maxLength = 40;
    name.value = ingredient.name || "";
    name.setAttribute("aria-label", "用料食材名");

    const amount = document.createElement("input");
    amount.type = "text";
    amount.className = "ingredient-amount";
    amount.maxLength = 20;
    amount.value = ingredient.amount || "";
    amount.setAttribute("aria-label", "用料数量");

    const unit = document.createElement("input");
    unit.type = "text";
    unit.className = "ingredient-unit";
    unit.maxLength = 20;
    unit.value = ingredient.unit || "";
    unit.setAttribute("aria-label", "用料单位");

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "ghost-button row-remove";
    remove.dataset.removeIngredient = "";
    remove.textContent = "删";
    remove.setAttribute("aria-label", "删除这样用料");

    row.append(name, amount, unit, remove);
    return row;
  }

  function refreshIngredientLabels() {
    Array.from(ingredientRows.children).forEach((row, index) => {
      const number = index + 1;
      row.querySelector(".ingredient-name").setAttribute("aria-label", "第 " + number + " 样用料的食材名");
      row.querySelector(".ingredient-amount").setAttribute("aria-label", "第 " + number + " 样用料的用量");
      row.querySelector(".ingredient-unit").setAttribute("aria-label", "第 " + number + " 样用料的单位");
      row.querySelector("[data-remove-ingredient]").setAttribute("aria-label", "删除第 " + number + " 样用料");
    });
  }

  function makeStepRow(step) {
    stepSequence += 1;
    const row = document.createElement("div");
    row.className = "step-edit-row";
    row.dataset.stepRow = "";

    const label = document.createElement("label");
    label.className = "step-label";
    label.htmlFor = "step-text-" + stepSequence;
    label.textContent = "第 1 步";

    const textarea = document.createElement("textarea");
    textarea.id = label.htmlFor;
    textarea.rows = 2;
    textarea.maxLength = 80;
    textarea.value = step || "";
    textarea.setAttribute("aria-label", "步骤内容");

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "ghost-button row-remove";
    remove.dataset.removeStep = "";
    remove.textContent = "删";
    remove.setAttribute("aria-label", "删除这一步");

    row.append(label, textarea, remove);
    return row;
  }

  function refreshStepLabels() {
    Array.from(stepRows.children).forEach((row, index) => {
      const number = index + 1;
      row.querySelector(".step-label").textContent = "第 " + number + " 步";
      row.querySelector("textarea").setAttribute("aria-label", "第 " + number + " 步的内容");
      row.querySelector("[data-remove-step]").setAttribute("aria-label", "删除第 " + number + " 步");
    });
  }

  function renderEditor(draft) {
    state.draft = draft;
    state.savedId = null;
    draftTitle.value = draft.title || "";
    draftDescription.value = draft.description || "";
    draftTime.value = draft.time_minutes ?? "";
    draftDifficulty.value = draft.difficulty === "medium" ? "medium" : "easy";
    draftServings.value = draft.servings ?? "";
    draftCalories.value = draft.calories_kcal ?? "";
    draftProtein.value = draft.protein_g ?? "";
    draftCarbs.value = draft.carbs_g ?? "";
    draftFat.value = draft.fat_g ?? "";
    draftPersonalization.textContent = draft.personalization_note || "";
    draftPersonalization.hidden = !draft.personalization_note;
    draftNutritionNotes.textContent = draft.nutrition_notes
      ? "营养特点：" + draft.nutrition_notes
      : "";
    draftNutritionNotes.hidden = !draft.nutrition_notes;

    ingredientRows.textContent = "";
    for (const ingredient of draft.ingredients || []) {
      ingredientRows.appendChild(makeIngredientRow(ingredient));
    }
    refreshIngredientLabels();

    stepRows.textContent = "";
    for (const step of draft.steps || []) {
      stepRows.appendChild(makeStepRow(step));
    }
    refreshStepLabels();

    draftReferenceList.textContent = "";
    const references = Array.isArray(draft.references) ? draft.references : [];
    draftResearchNote.textContent = draft.research_note || "";
    for (const reference of references) {
      const item = document.createElement("li");
      const link = document.createElement("a");
      link.href = reference.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = reference.title || reference.url;
      item.appendChild(link);
      if (reference.snippet) {
        const snippet = document.createElement("p");
        snippet.textContent = reference.snippet;
        item.appendChild(snippet);
      }
      draftReferenceList.appendChild(item);
    }
    draftReferences.hidden = !(references.length || draftResearchNote.textContent);

    saveBtn.disabled = false;
    saveBtn.textContent = "保存到我的菜谱";
    setStatus(saveStatus, "", "");
    savedActions.hidden = true;
    previewEmpty.hidden = true;
    recipeEditor.hidden = false;
    draftTitle.focus();
  }

  function readNumber(input, label, min, max, options = {}) {
    const raw = String(input.value || "").trim();
    if (!raw) {
      if (options.optional) return null;
      throw new Error(label + "不能为空。");
    }
    const number = Number(raw);
    if (!Number.isFinite(number) || number < min || number > max) {
      throw new Error(label + "要在 " + min + " 到 " + max + " 之间。");
    }
    if (options.integer && !Number.isInteger(number)) {
      throw new Error(label + "要填整数。");
    }
    return number;
  }

  function collectDraft() {
    const title = draftTitle.value.trim();
    if (!title || title.length > 40) {
      throw new Error("菜名要写 1 到 40 个字。");
    }
    const description = draftDescription.value.trim();
    if (description.length > 200) {
      throw new Error("简介最多 200 个字。");
    }
    const ingredients = Array.from(ingredientRows.children).map((row) => ({
      name: row.querySelector(".ingredient-name").value.trim(),
      amount: row.querySelector(".ingredient-amount").value.trim() || "适量",
      unit: row.querySelector(".ingredient-unit").value.trim(),
    }));
    if (ingredients.length < 2) {
      throw new Error("用料至少要有 2 样。");
    }
    if (ingredients.some((item) => !item.name)) {
      throw new Error("每样用料都要有食材名。");
    }
    if (ingredients.some((item) => item.name.length > 40 || item.amount.length > 20 || item.unit.length > 20)) {
      throw new Error("用料名称、用量和单位要按输入框的提示填写。");
    }

    const steps = Array.from(stepRows.children).map((row) => row.querySelector("textarea").value.trim());
    if (steps.length < 3) {
      throw new Error("步骤至少要有 3 步。");
    }
    if (steps.some((step) => !step)) {
      throw new Error("每一步都要写内容。");
    }
    if (steps.some((step) => step.length > 80)) {
      throw new Error("每一步最多 80 个字。");
    }

    return {
      title,
      description,
      ingredients,
      steps,
      time_minutes: readNumber(draftTime, "预计用时", 5, 180, { integer: true }),
      difficulty: draftDifficulty.value === "medium" ? "medium" : "easy",
      servings: readNumber(draftServings, "份数", 1, 10, { integer: true }),
      calories_kcal: readNumber(draftCalories, "每份热量", 0, 5000, { integer: true }),
      protein_g: readNumber(draftProtein, "蛋白质", 0, 500),
      carbs_g: readNumber(draftCarbs, "碳水", 0, 1000, { optional: true }),
      fat_g: readNumber(draftFat, "脂肪", 0, 1000, { optional: true }),
      goal_tags: Array.isArray(state.draft?.goal_tags) ? state.draft.goal_tags : [],
    };
  }

  async function loadPage() {
    loading.hidden = false;
    errorBox.hidden = true;
    workspace.hidden = true;
    if (!token) {
      showError("请先登录，再制定菜谱。可以返回聊天页登录。");
      return;
    }
    try {
      const pantry = await api("/api/pantry/items");
      state.pantry = Array.isArray(pantry) ? pantry : [];
      loading.hidden = true;
      workspace.hidden = false;
      renderPantry();
    } catch (error) {
      showError(error.message || "冰箱食材没有加载出来，请稍后重试。");
    }
  }

  ingredientForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    setStatus(generateStatus, "", "");
    const ingredients = checkedPantry();
    const extra = parseExtraIngredients(extraIngredients.value);
    if (!ingredients.length && !extra.length) {
      setStatus(generateStatus, "先勾一样冰箱食材，或在下面写一个想吃的。", "error");
      extraIngredients.focus();
      return;
    }
    if (extra.length > 30) {
      setStatus(generateStatus, "冰箱外的食材最多写 30 样。", "error");
      extraIngredients.focus();
      return;
    }
    let servings;
    try {
      servings = readNumber(servingsInput, "份数", 1, 10, { integer: true });
    } catch (error) {
      setStatus(generateStatus, error.message, "error");
      servingsInput.focus();
      return;
    }

    generateBtn.disabled = true;
    const originalLabel = generateBtn.textContent;
    generateBtn.textContent = "正在写菜谱…";
    setStatus(generateStatus, "正在按这些食材写一份菜谱，请稍等。", "");
    try {
      const draft = await api("/api/recipes/generate", {
        method: "POST",
        body: JSON.stringify({
          ingredients,
          extra_ingredients: extra,
          goal: goalSelect.value || null,
          cuisine: cuisineInput.value.trim() || null,
          servings,
        }),
      });
      renderEditor(draft);
      setStatus(generateStatus, "菜谱写好了。先看看，再改成你想做的样子。", "success");
      recipeEditor.scrollIntoView({ block: "start" });
    } catch (error) {
      setStatus(generateStatus, error.message || "生成失败，请重试。", "error");
    } finally {
      generateBtn.disabled = false;
      generateBtn.textContent = originalLabel;
    }
  });

  addIngredientBtn.addEventListener("click", () => {
    const row = makeIngredientRow({ name: "", amount: "", unit: "" });
    ingredientRows.appendChild(row);
    refreshIngredientLabels();
    row.querySelector(".ingredient-name").focus();
  });

  addStepBtn.addEventListener("click", () => {
    const row = makeStepRow("");
    stepRows.appendChild(row);
    refreshStepLabels();
    row.querySelector("textarea").focus();
  });

  ingredientRows.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-remove-ingredient]");
    if (!button) return;
    const row = button.closest("[data-ingredient-row]");
    if (row) row.remove();
    refreshIngredientLabels();
  });

  stepRows.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-remove-step]");
    if (!button) return;
    const row = button.closest("[data-step-row]");
    if (row) row.remove();
    refreshStepLabels();
  });

  draftForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    setStatus(saveStatus, "", "");
    if (!state.draft) {
      setStatus(saveStatus, "还没有生成菜谱，先回上一步。", "error");
      return;
    }
    let payload;
    try {
      payload = collectDraft();
    } catch (error) {
      setStatus(saveStatus, error.message, "error");
      return;
    }
    saveBtn.disabled = true;
    const originalLabel = saveBtn.textContent;
    saveBtn.textContent = "正在保存…";
    try {
      const saved = await api("/api/recipes/custom", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      state.savedId = saved.id;
      state.draft = saved;
      savedViewLink.href = "/ui/recipe/" + encodeURIComponent(saved.id);
      savedActions.hidden = false;
      setStatus(saveStatus, "已经存进「我的菜谱」了。", "success");
      saveBtn.textContent = "已保存";
    } catch (error) {
      saveBtn.disabled = false;
      saveBtn.textContent = originalLabel;
      setStatus(saveStatus, error.message || "没有保存成功，请稍后再试。", "error");
    }
  });

  retryBtn.addEventListener("click", loadPage);
  void loadPage();
})();
