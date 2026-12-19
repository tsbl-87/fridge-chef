(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const cookedBtn = $("cookedBtn");
  const cookedStatus = $("cookedStatus");
  const historyList = $("cookHistoryList");
  const historyEmpty = $("cookHistoryEmpty");
  const historyStatus = $("cookHistoryStatus");

  function message(data, fallback) {
    if (data && typeof data.detail === "string") return data.detail;
    return fallback;
  }

  function dateText(value) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleString("zh-CN", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  async function loadHistory() {
    if (!historyList) return;
    try {
      const response = await fetch("/api/cook-history?limit=20");
      let data = null;
      try { data = await response.json(); } catch (_error) { data = null; }
      if (response.status === 401) {
        if (historyStatus) historyStatus.textContent = "请先登录后查看做菜历史。";
        return;
      }
      if (!response.ok) {
        if (historyStatus) historyStatus.textContent = message(data, "做菜历史加载失败了。");
        return;
      }
      historyList.replaceChildren();
      const items = data.items || [];
      historyEmpty.hidden = items.length > 0;
      for (const item of items) {
        const li = document.createElement("li");
        li.className = "my-recipe-item";
        const link = document.createElement("a");
        link.href = "/ui/recipe/" + encodeURIComponent(item.recipe_id);
        link.textContent = item.recipe_title;
        const when = document.createElement("span");
        when.className = "my-recipe-meta";
        when.textContent = "做过 · " + dateText(item.cooked_at);
        li.append(link, " ", when);
        historyList.appendChild(li);
      }
      if (historyStatus) historyStatus.textContent = "";
    } catch (_error) {
      if (historyStatus) historyStatus.textContent = "做菜历史加载失败了。";
    }
  }

  async function logCook() {
    if (!cookedBtn) return;
    const match = window.location.pathname.match(/\/ui\/recipe\/(\d+)\/?$/);
    if (!match) return;
    cookedBtn.disabled = true;
    try {
      const response = await fetch("/api/cook-history", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ recipe_id: Number(match[1]) }),
      });
      let data = null;
      try { data = await response.json(); } catch (_error) { data = null; }
      if (response.status === 401) {
        cookedStatus.textContent = "请先登录再记做菜历史。";
        return;
      }
      if (!response.ok) {
        cookedStatus.textContent = message(data, "记做菜历史失败了，请稍后再试。");
        return;
      }
      cookedStatus.textContent = `已记下：${dateText(data.cooked_at)} 做过这道菜。`;
    } catch (_error) {
      cookedStatus.textContent = "记做菜历史失败了，请稍后再试。";
    } finally {
      cookedBtn.disabled = false;
    }
  }

  if (cookedBtn) cookedBtn.addEventListener("click", logCook);
  loadHistory();
})();
