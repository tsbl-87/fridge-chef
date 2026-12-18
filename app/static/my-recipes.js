(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const TOKEN_KEY = "fridgechef_token";
  const token = localStorage.getItem(TOKEN_KEY) || "";

  const loading = $("myLoading");
  const errorBox = $("myError");
  const errorText = $("myErrorText");
  const content = $("myContent");
  const summary = $("mySummary");
  const status = $("myStatus");
  const empty = $("myEmpty");
  const recipeList = $("recipeList");
  const retryBtn = $("myRetryBtn");

  const state = { recipes: [] };

  function readError(data, fallback) {
    if (!data) return fallback;
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) {
      return data.detail.map((item) => item.msg || String(item)).join("；");
    }
    if (typeof data.message === "string") return data.message;
    return fallback;
  }

  function setStatus(message, kind) {
    status.textContent = message || "";
    status.classList.toggle("is-error", kind === "error");
    status.classList.toggle("is-success", kind === "success");
  }

  function showError(message) {
    loading.hidden = true;
    content.hidden = true;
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

  function formatNumber(value, digits = 1) {
    const number = Number(value);
    if (!Number.isFinite(number)) return "0";
    return number.toLocaleString("zh-CN", {
      useGrouping: false,
      minimumFractionDigits: 0,
      maximumFractionDigits: digits,
    });
  }

  function difficultyLabel(value) {
    if (value === "easy") return "简单";
    if (value === "medium") return "中等";
    return value || "";
  }

  function renderRecipes() {
    recipeList.textContent = "";
    const recipes = state.recipes;
    summary.textContent = recipes.length
      ? "一共 " + recipes.length + " 道，只有你能看到。"
      : "";
    empty.hidden = recipes.length > 0;

    for (const recipe of recipes) {
      const item = document.createElement("li");
      item.className = "my-recipe-card";
      item.dataset.recipeId = String(recipe.id);

      const main = document.createElement("div");
      main.className = "my-recipe-main";

      const head = document.createElement("div");
      head.className = "my-recipe-head";
      const title = document.createElement("h2");
      title.className = "my-recipe-title";
      const link = document.createElement("a");
      link.href = "/ui/recipe/" + encodeURIComponent(recipe.id);
      link.textContent = recipe.title || "未命名菜谱";
      title.appendChild(link);
      const marks = document.createElement("div");
      marks.className = "my-recipe-marks";
      const customMark = document.createElement("span");
      customMark.className = "recipe-mark";
      customMark.textContent = "自定义";
      const sourceMark = document.createElement("span");
      sourceMark.className = "recipe-mark";
      sourceMark.textContent = recipe.source === "ai" ? "AI 生成" : "我的菜谱";
      marks.append(customMark, sourceMark);
      head.append(title, marks);
      main.appendChild(head);

      if (recipe.description) {
        const description = document.createElement("p");
        description.className = "my-recipe-description";
        description.textContent = recipe.description;
        main.appendChild(description);
      }

      const meta = document.createElement("p");
      meta.className = "my-recipe-meta";
      meta.textContent =
        recipe.time_minutes + " 分钟 · " + difficultyLabel(recipe.difficulty) +
        " · " + recipe.servings + " 人份 · 每份 " + formatNumber(recipe.calories_kcal) +
        " kcal · 蛋白质 " + formatNumber(recipe.protein_g) + " g";
      main.appendChild(meta);

      const actions = document.createElement("div");
      actions.className = "my-recipe-actions";
      const view = document.createElement("a");
      view.className = "ghost-button";
      view.href = "/ui/recipe/" + encodeURIComponent(recipe.id);
      view.textContent = "看做法";
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "ghost-button";
      remove.dataset.deleteId = String(recipe.id);
      remove.dataset.deleteTitle = recipe.title || "未命名菜谱";
      remove.setAttribute("aria-label", "删除菜谱 " + (recipe.title || "未命名菜谱"));
      remove.textContent = "删除";
      actions.append(view, remove);

      item.append(main, actions);
      recipeList.appendChild(item);
    }
  }

  async function loadRecipes() {
    loading.hidden = false;
    errorBox.hidden = true;
    content.hidden = true;
    setStatus("", "");
    if (!token) {
      showError("请先登录，再看你的菜谱。可以返回聊天页登录。");
      return;
    }
    try {
      const recipes = await api("/api/recipes/mine");
      state.recipes = Array.isArray(recipes) ? recipes : [];
      renderRecipes();
      loading.hidden = true;
      content.hidden = false;
    } catch (error) {
      showError(error.message || "你的菜谱没有加载出来，请稍后重试。");
    }
  }

  recipeList.addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-delete-id]");
    if (!button) return;
    const id = button.dataset.deleteId;
    const title = button.dataset.deleteTitle || "这道菜";
    if (!window.confirm("确定删除「" + title + "」吗？删除后不能恢复。")) return;
    setStatus("", "");
    button.disabled = true;
    const originalLabel = button.textContent;
    button.textContent = "删除中…";
    try {
      await api("/api/recipes/" + encodeURIComponent(id), { method: "DELETE" });
      state.recipes = state.recipes.filter((recipe) => String(recipe.id) !== String(id));
      renderRecipes();
      setStatus("已删除「" + title + "」。", "success");
    } catch (error) {
      button.disabled = false;
      button.textContent = originalLabel;
      setStatus(error.message || "没有删掉，请稍后再试。", "error");
    }
  });

  retryBtn.addEventListener("click", loadRecipes);
  void loadRecipes();
})();
