(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const m = window.location.pathname.match(/^\/ui\/recipe\/(\d+)/);
  const recipeId = m ? Number(m[1]) : null;
  if (!recipeId || !$("replacePanel")) return;
  const ingredientSelect = $("replaceIngredient");
  const replacementInput = $("replaceWith");
  const previewBtn = $("replacePreviewBtn");
  const saveBtn = $("replaceSaveBtn");
  const resultBox = $("replaceResult");
  const summary = $("replaceSummary");
  const statusEl = $("replaceStatus");
  let pending = null;
  let requestSeq = 0;

  function tr(source, params) {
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
    try { response = await fetch(path, options); } catch (_error) { throw new Error(tr("网络开小差了，请稍后再试。")); }
    if (response.status === 401) throw new Error(tr("请先登录。"));
    if (!response.ok) throw new Error(await errorText(response));
    return response.json();
  }
  function setStatus(text, kind) {
    statusEl.textContent = text || "";
    statusEl.classList.toggle("is-error", kind === "error");
    statusEl.classList.toggle("is-success", kind === "success");
  }
  function currentInput() {
    return { ingredient: ingredientSelect.value, replacement: replacementInput.value.trim() };
  }
  function pendingMatches(input) {
    return Boolean(pending && pending.ingredient === input.ingredient
      && pending.replacementInput === input.replacement);
  }
  function invalidatePreview(message) {
    pending = null;
    requestSeq += 1;
    resultBox.hidden = true;
    summary.textContent = "";
    saveBtn.disabled = true;
    saveBtn.textContent = tr("保存为我的新菜谱");
    previewBtn.disabled = false;
    if (message) setStatus(message, "");
  }
  function fillIngredientSelect(recipe) {
    const select = ingredientSelect;
    select.textContent = "";
    const seen = new Set();
    for (const item of recipe.ingredients || []) {
      const name = String(item.name || "").trim();
      if (!name || seen.has(name)) continue;
      seen.add(name);
      const option = document.createElement("option");
      option.value = name;
      option.textContent = name;
      select.appendChild(option);
    }
  }
  async function loadRecipe() {
    try {
      const recipe = await api("/api/recipes/" + recipeId);
      fillIngredientSelect(recipe);
    } catch (_error) { /* 只影响换食材面板，不挡住菜谱本身 */ }
  }
  async function preview(save) {
    const input = currentInput();
    if (!input.ingredient) { setStatus(tr("先选一个要替换的食材。"), "error"); return; }
    if (save) {
      if (!pendingMatches(input)) {
        invalidatePreview(tr("输入已变化，请重新预览。"));
        return;
      }
      const snapshot = { ingredient: pending.ingredient, replacementInput: pending.replacementInput };
      const requestId = ++requestSeq;
      previewBtn.disabled = true;
      saveBtn.disabled = true;
      ingredientSelect.disabled = true;
      replacementInput.disabled = true;
      setStatus(tr("正在保存新菜谱…"), "");
      try {
        const data = await api("/api/recipes/" + recipeId + "/replace-ingredient", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            ingredient: snapshot.ingredient,
            replacement: snapshot.replacementInput || null,
            save: true,
          }),
        });
        if (requestId !== requestSeq) return;
        pending = null;
        setStatus(tr("已保存为我的新菜谱（编号 {id}）。", { id: data.saved_recipe_id }), "success");
        const link = document.createElement("a");
        link.href = "/ui/recipe/" + data.saved_recipe_id;
        link.className = "ghost-button";
        link.textContent = tr("打开新菜谱");
        link.style.marginLeft = "8px";
        statusEl.appendChild(link);
        saveBtn.textContent = tr("已保存");
        saveBtn.disabled = true;
      } catch (error) {
        if (requestId !== requestSeq) return;
        setStatus(error.message || tr("操作没有成功，请稍后再试。"), "error");
      } finally {
        if (requestId === requestSeq) {
          ingredientSelect.disabled = false;
          replacementInput.disabled = false;
          previewBtn.disabled = false;
          saveBtn.disabled = !pendingMatches(currentInput());
        }
      }
      return;
    }
    const requestId = ++requestSeq;
    pending = null;
    resultBox.hidden = true;
    summary.textContent = "";
    saveBtn.disabled = true;
    previewBtn.disabled = true;
    setStatus(tr("正在按营养接近度找替代…"), "");
    try {
      const data = await api("/api/recipes/" + recipeId + "/replace-ingredient", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ingredient: input.ingredient, replacement: input.replacement || null, save: false }),
      });
      if (requestId !== requestSeq) return;
      const afterInput = currentInput();
      if (afterInput.ingredient !== input.ingredient || afterInput.replacement !== input.replacement) return;
      const resolved = String(data.replacement || "").trim();
      replacementInput.value = resolved;
      pending = { ingredient: input.ingredient, replacementInput: resolved };
      const old = data.old_per_serving || {};
      const now = data.new_per_serving || {};
      const balance = tr(
        "{replaced} → {replacement}：{before} g 换成 {after} g；每份热量 {old_cal} → {new_cal} kcal（变化 {pct}%），蛋白质 {old_protein} → {new_protein} g，碳水 {old_carbs} → {new_carbs} g，脂肪 {old_fat} → {new_fat} g。",
        {
          replaced: data.replaced,
          replacement: data.replacement,
          before: data.grams_before,
          after: data.grams_after,
          old_cal: old.calories_kcal,
          new_cal: now.calories_kcal,
          pct: data.calorie_change_pct,
          old_protein: old.protein_g,
          new_protein: now.protein_g,
          old_carbs: old.carbs_g,
          new_carbs: now.carbs_g,
          old_fat: old.fat_g,
          new_fat: now.fat_g,
        },
      );
      summary.textContent = balance + " " + tr(
        data.within_5_percent ? "热量波动在 5% 以内。" : "热量波动超过 5%，请留意份量。"
      );
      resultBox.hidden = false;
      saveBtn.disabled = false;
      setStatus(tr("预览完成；确认后可保存为新的自定义菜谱，不会改原菜谱。"), "success");
    } catch (error) {
      if (requestId !== requestSeq) return;
      pending = null;
      resultBox.hidden = true;
      summary.textContent = "";
      saveBtn.disabled = true;
      setStatus(error.message || tr("替换失败，请稍后再试。"), "error");
    } finally {
      if (requestId === requestSeq) previewBtn.disabled = false;
    }
  }
  previewBtn.addEventListener("click", () => preview(false));
  saveBtn.addEventListener("click", () => preview(true));
  replacementInput.addEventListener("input", () => invalidatePreview(tr("输入已变化，请重新预览。")));
  replacementInput.addEventListener("change", () => invalidatePreview(tr("输入已变化，请重新预览。")));
  ingredientSelect.addEventListener("input", () => invalidatePreview(tr("输入已变化，请重新预览。")));
  ingredientSelect.addEventListener("change", () => invalidatePreview(tr("输入已变化，请重新预览。")));
  loadRecipe();
})();
