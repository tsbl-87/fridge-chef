(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const TOKEN_KEY = "fridgechef_token";
  const token = localStorage.getItem(TOKEN_KEY) || "";

  const loading = $("favoritesLoading");
  const errorBox = $("favoritesError");
  const errorText = $("favoritesErrorText");
  const content = $("favoritesContent");
  const favoritesList = $("favoritesList");
  const favoritesEmpty = $("favoritesEmpty");
  const favoritesEmptyTitle = $("favoritesEmptyTitle");
  const favoritesEmptyText = $("favoritesEmptyText");
  const favoritesSummary = $("favoritesSummary");
  const favoriteProfileSummary = $("favoriteProfileSummary");
  const favoritesStatus = $("favoritesStatus");
  const favoriteGroups = $("favoriteGroups");
  const groupForm = $("groupForm");
  const groupName = $("groupName");
  const groupSubmit = $("groupSubmit");
  const groupStatus = $("groupStatus");
  const retryBtn = $("favoritesRetryBtn");

  const state = { favorites: [], groups: [], activeGroup: "", profile: null };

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
    if (!response.ok) throw new Error(readError(data, "操作没有成功，请稍后再试。"));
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

  function groupCount(name) {
    return state.favorites.filter((favorite) => favorite.group_name === name).length;
  }

  function renderGroups() {
    favoriteGroups.textContent = "";
    const allButton = document.createElement("button");
    allButton.type = "button";
    allButton.className = "group-chip";
    allButton.dataset.group = "";
    allButton.setAttribute("aria-pressed", state.activeGroup === "" ? "true" : "false");
    allButton.textContent = "全部 " + state.favorites.length;
    favoriteGroups.appendChild(allButton);
    for (const group of state.groups) {
      const name = group.name;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "group-chip";
      button.dataset.group = name;
      button.setAttribute("aria-pressed", state.activeGroup === name ? "true" : "false");
      button.textContent = name + " " + groupCount(name);
      favoriteGroups.appendChild(button);
    }
  }

  function buildGroupOptions(selected) {
    const select = document.createElement("select");
    const empty = document.createElement("option");
    empty.value = "";
    empty.textContent = "未分组";
    select.appendChild(empty);
    const names = state.groups.map((group) => group.name);
    if (selected && !names.includes(selected)) names.push(selected);
    for (const name of names) {
      const option = document.createElement("option");
      option.value = name;
      option.textContent = name;
      select.appendChild(option);
    }
    select.value = selected || "";
    return select;
  }

  function addText(parent, tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    element.textContent = text;
    parent.appendChild(element);
    return element;
  }

  function renderFavorites() {
    favoritesList.textContent = "";
    const visible = state.activeGroup
      ? state.favorites.filter((favorite) => favorite.group_name === state.activeGroup)
      : state.favorites;
    favoritesSummary.textContent = state.activeGroup
      ? "「" + state.activeGroup + "」里有 " + visible.length + " 道，收藏共 " + state.favorites.length + " 道。"
      : "共 " + state.favorites.length + " 道收藏。";
    favoritesEmpty.hidden = visible.length > 0;
    if (!visible.length) {
      favoritesEmptyTitle.textContent = state.favorites.length ? "这个分组里还没有菜" : "还没有收藏的菜";
      favoritesEmptyText.textContent = state.favorites.length
        ? "换一个分组看看，或给收藏改个分组。"
        : "打开一道菜谱，点「收藏」，它会出现在这里。";
    }

    for (const favorite of visible) {
      const recipe = favorite.recipe || {};
      const item = document.createElement("li");
      item.className = "my-recipe-card favorite-card";
      item.dataset.favoriteId = String(favorite.id);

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
      head.appendChild(title);
      const groupLabel = document.createElement("span");
      groupLabel.className = "recipe-mark";
      groupLabel.textContent = favorite.group_name || "未分组";
      head.appendChild(groupLabel);
      main.appendChild(head);

      if (recipe.description) addText(main, "p", "my-recipe-description", recipe.description);
      addText(
        main,
        "p",
        "my-recipe-meta",
        recipe.time_minutes + " 分钟 · " + difficultyLabel(recipe.difficulty) +
          " · " + formatNumber(recipe.calories_kcal) + " kcal · 蛋白质 " +
          formatNumber(recipe.protein_g) + " g"
      );
      addText(main, "p", "favorite-note-text", favorite.note ? "备注：" + favorite.note : "还没写备注");

      const actions = document.createElement("div");
      actions.className = "my-recipe-actions favorite-actions";
      const view = document.createElement("a");
      view.className = "ghost-button";
      view.href = "/ui/recipe/" + encodeURIComponent(recipe.id);
      view.textContent = "看做法";
      actions.appendChild(view);
      const unfavorite = document.createElement("button");
      unfavorite.type = "button";
      unfavorite.className = "ghost-button";
      unfavorite.dataset.unfavorite = String(favorite.id);
      unfavorite.textContent = "取消收藏";
      actions.appendChild(unfavorite);
      if (recipe.is_custom) {
        const deleteDish = document.createElement("button");
        deleteDish.type = "button";
        deleteDish.className = "ghost-button";
        deleteDish.dataset.deleteDish = String(recipe.id);
        deleteDish.dataset.deleteTitle = recipe.title || "未命名菜谱";
        deleteDish.textContent = "删除这道菜";
        actions.appendChild(deleteDish);
      }
      const details = document.createElement("details");
      details.className = "favorite-edit";
      const summary = document.createElement("summary");
      summary.textContent = "改备注 / 分组";
      details.appendChild(summary);
      const form = document.createElement("form");
      form.className = "favorite-edit-form";
      form.dataset.editFavorite = String(favorite.id);
      const noteLabel = document.createElement("label");
      noteLabel.htmlFor = "favorite-note-" + favorite.id;
      noteLabel.textContent = "备注";
      const noteInput = document.createElement("textarea");
      noteInput.id = noteLabel.htmlFor;
      noteInput.rows = 2;
      noteInput.maxLength = 300;
      noteInput.value = favorite.note || "";
      const groupLabelEdit = document.createElement("label");
      groupLabelEdit.htmlFor = "favorite-group-" + favorite.id;
      groupLabelEdit.textContent = "分组";
      const groupSelect = buildGroupOptions(favorite.group_name);
      groupSelect.id = groupLabelEdit.htmlFor;
      const save = document.createElement("button");
      save.type = "submit";
      save.className = "primary-button";
      save.textContent = "保存备注";
      const editStatus = document.createElement("p");
      editStatus.className = "form-status";
      editStatus.setAttribute("role", "status");
      form.append(noteLabel, noteInput, groupLabelEdit, groupSelect, save, editStatus);
      details.appendChild(form);
      actions.appendChild(details);

      item.append(main, actions);
      favoritesList.appendChild(item);
    }
  }

  async function refreshData() {
    const [favorites, groups, profile] = await Promise.all([
      api("/api/recipes/favorites"),
      api("/api/recipes/favorites/groups"),
      api("/api/recipes/favorites/profile"),
    ]);
    state.favorites = Array.isArray(favorites) ? favorites : [];
    state.groups = Array.isArray(groups) ? groups : [];
    state.profile = profile || null;
    favoriteProfileSummary.textContent = state.profile && state.profile.summary
      ? "收藏画像：" + state.profile.summary
      : "";
    favoriteProfileSummary.hidden = !favoriteProfileSummary.textContent;
    if (state.activeGroup && !state.groups.some((group) => group.name === state.activeGroup)) {
      state.activeGroup = "";
    }
    renderGroups();
    renderFavorites();
  }

  async function loadAll() {
    loading.hidden = false;
    errorBox.hidden = true;
    content.hidden = true;
    if (!token) {
      showError("请先登录，再看你的收藏。可以返回聊天页登录。");
      return;
    }
    try {
      await refreshData();
      loading.hidden = true;
      content.hidden = false;
    } catch (error) {
      showError(error.message || "你的收藏没有加载出来，请稍后重试。");
    }
  }

  favoriteGroups.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-group]");
    if (!button) return;
    state.activeGroup = button.dataset.group || "";
    renderGroups();
    renderFavorites();
  });

  groupForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    setStatus(groupStatus, "", "");
    const name = groupName.value.trim();
    if (!name) {
      setStatus(groupStatus, "先写一个分组名。", "error");
      groupName.focus();
      return;
    }
    groupSubmit.disabled = true;
    try {
      await api("/api/recipes/favorites/groups", {
        method: "POST",
        body: JSON.stringify({ name }),
      });
      groupName.value = "";
      state.activeGroup = name;
      await refreshData();
      setStatus(groupStatus, "已新建分组「" + name + "」。", "success");
    } catch (error) {
      setStatus(groupStatus, error.message || "分组没有建好，请稍后再试。", "error");
    } finally {
      groupSubmit.disabled = false;
    }
  });

  favoritesList.addEventListener("click", async (event) => {
    const unfavoriteButton = event.target.closest("button[data-unfavorite]");
    if (unfavoriteButton) {
      const favorite = state.favorites.find(
        (item) => String(item.id) === unfavoriteButton.dataset.unfavorite
      );
      if (!favorite) return;
      const title = (favorite.recipe || {}).title || "这道菜";
      if (!window.confirm("确定取消收藏「" + title + "」吗？")) return;
      unfavoriteButton.disabled = true;
      try {
        await api("/api/recipes/favorites/" + encodeURIComponent(favorite.id), { method: "DELETE" });
        await refreshData();
        setStatus(favoritesStatus, "已取消收藏「" + title + "」。", "success");
      } catch (error) {
        unfavoriteButton.disabled = false;
        setStatus(favoritesStatus, error.message || "没有取消成功，请稍后再试。", "error");
      }
      return;
    }

    const deleteButton = event.target.closest("button[data-delete-dish]");
    if (deleteButton) {
      const title = deleteButton.dataset.deleteTitle || "这道菜";
      if (!window.confirm("确定删除「" + title + "」吗？删除后不能恢复。")) return;
      deleteButton.disabled = true;
      try {
        await api("/api/recipes/" + encodeURIComponent(deleteButton.dataset.deleteDish), {
          method: "DELETE",
        });
        await refreshData();
        setStatus(favoritesStatus, "已删除「" + title + "」。", "success");
      } catch (error) {
        deleteButton.disabled = false;
        setStatus(favoritesStatus, error.message || "没有删掉，请稍后再试。", "error");
      }
    }
  });

  favoritesList.addEventListener("submit", async (event) => {
    const form = event.target.closest("form[data-edit-favorite]");
    if (!form) return;
    event.preventDefault();
    const favoriteId = form.dataset.editFavorite;
    const textarea = form.querySelector("textarea");
    const select = form.querySelector("select");
    const editStatus = form.querySelector(".form-status");
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      const result = await api("/api/recipes/favorites/" + encodeURIComponent(favoriteId), {
        method: "PATCH",
        body: JSON.stringify({
          note: textarea.value.trim(),
          group_name: select.value || null,
        }),
      });
      await refreshData();
      setStatus(favoritesStatus, "已保存收藏备注" + (select.value ? "，分到「" + select.value + "」。" : "。"), "success");
      void result;
    } catch (error) {
      button.disabled = false;
      setStatus(editStatus, error.message || "没有保存成功，请稍后再试。", "error");
    }
  });

  retryBtn.addEventListener("click", loadAll);
  void loadAll();
})();
