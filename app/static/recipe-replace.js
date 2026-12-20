(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const m = window.location.pathname.match(/^\/ui\/recipe\/(\d+)/);
  const recipeId = m ? Number(m[1]) : null;
  if (!recipeId || !$("replacePanel")) return;
  let pending = null;

  async function errorText(response) {
    let data = null;
    try { data = await response.json(); } catch (_error) { /* ignore */ }
    if (data && typeof data.detail === "string") return data.detail;
    return "操作没有成功，请稍后再试。";
  }
  async function api(path, options = {}) {
    let response;
    try { response = await fetch(path, options); } catch (_error) { throw new Error("网络开小差了，请稍后再试。"); }
    if (response.status === 401) throw new Error("请先登录。");
    if (!response.ok) throw new Error(await errorText(response));
    return response.json();
  }
  function setStatus(text, kind) {
    const el = $("replaceStatus");
    el.textContent = text || "";
    el.classList.toggle("is-error", kind === "error");
    el.classList.toggle("is-success", kind === "success");
  }
  function fillIngredientSelect(recipe) {
    const select = $("replaceIngredient");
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
    const ingredient = $("replaceIngredient").value;
    if (!ingredient) { setStatus("先选一个要替换的食材。", "error"); return; }
    if (!save && $("replaceWith").value.trim() === "" && pending && pending.ingredient === ingredient) {
      /* 保留用户输入，继续按自动候选 */
    }
    const replacement = $("replaceWith").value.trim();
    $("replacePreviewBtn").disabled = true;
    $("replaceSaveBtn").disabled = true;
    setStatus(save ? "正在保存新菜谱…" : "正在按营养接近度找替代…", "");
    try {
      const data = await api("/api/recipes/" + recipeId + "/replace-ingredient", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ingredient, replacement: replacement || null, save: Boolean(save) }),
      });
      if (save) {
        setStatus("已保存为我的新菜谱（编号 " + data.saved_recipe_id + "）。", "success");
        const link = document.createElement("a");
        link.href = "/ui/recipe/" + data.saved_recipe_id;
        link.className = "ghost-button";
        link.textContent = "打开新菜谱";
        link.style.marginLeft = "8px";
        $("replaceStatus").appendChild(link);
        return;
      }
      pending = { ingredient, replacement: data.replacement };
      $("replaceWith").value = data.replacement;
      const old = data.old_per_serving || {};
      const now = data.new_per_serving || {};
      $("replaceSummary").textContent =
        data.replaced + " → " + data.replacement + "：" + data.grams_before + " g 换成 " + data.grams_after + " g；" +
        "每份热量 " + old.calories_kcal + " → " + now.calories_kcal + " kcal（变化 " + data.calorie_change_pct + "%），" +
        "蛋白质 " + old.protein_g + " → " + now.protein_g + " g，碳水 " + old.carbs_g + " → " + now.carbs_g + " g，脂肪 " + old.fat_g + " → " + now.fat_g + " g。" +
        (data.within_5_percent ? " 热量波动在 5% 以内。" : " 热量波动超过 5%，请留意份量。");
      $("replaceResult").hidden = false;
      $("replaceSaveBtn").disabled = false;
      setStatus("预览完成；确认后可保存为新的自定义菜谱，不会改原菜谱。", "success");
    } catch (error) {
      setStatus(error.message || "替换失败，请稍后再试。", "error");
      $("replaceResult").hidden = true;
    } finally {
      $("replacePreviewBtn").disabled = false;
      if (!save) $("replaceSaveBtn").disabled = false;
    }
  }
  $("replacePreviewBtn").addEventListener("click", () => preview(false));
  $("replaceSaveBtn").addEventListener("click", () => preview(true));
  loadRecipe();
})();
