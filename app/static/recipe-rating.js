(() => {
  "use strict";

  const stars = Array.from(document.querySelectorAll(".rating-star"));
  const summary = document.getElementById("ratingSummary");
  const status = document.getElementById("ratingStatus");
  if (!stars.length || !summary || !status) return;

  const match = window.location.pathname.match(/\/ui\/recipe\/(\d+)\/?$/);
  const recipeId = match ? match[1] : null;
  if (!recipeId) return;

  function showSummary(avg, count) {
    if (!count || avg === null || avg === undefined) {
      summary.textContent = "还没有人评分，来做第一个吧。";
      return;
    }
    summary.textContent = `平均 ${Number(avg).toFixed(1)} 星 · ${count} 人评分`;
  }

  async function loadSummary() {
    try {
      const response = await fetch("/api/recipes/" + encodeURIComponent(recipeId));
      if (!response.ok) return;
      const recipe = await response.json();
      showSummary(recipe.rating_avg, recipe.rating_count);
    } catch (_error) {
      summary.textContent = "评分暂时读不到。";
    }
  }

  function setPressed(value) {
    for (const button of stars) {
      button.setAttribute("aria-pressed", String(Number(button.dataset.rating) === value));
    }
  }

  async function rate(value) {
    status.textContent = "正在提交评分…";
    try {
      const response = await fetch(
        "/api/recipes/" + encodeURIComponent(recipeId) + "/rate",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ rating: value }),
        }
      );
      let data = null;
      try { data = await response.json(); } catch (_error) { data = null; }
      if (response.status === 401) {
        status.textContent = "请先在聊天页登录，再回来评分。";
        return;
      }
      if (!response.ok) {
        status.textContent = (data && typeof data.detail === "string")
          ? data.detail
          : "评分提交失败了，请稍后再试。";
        return;
      }
      setPressed(value);
      showSummary(data.rating_avg, data.rating_count);
      status.textContent = `已打 ${value} 星（同一道菜再次打分可修改）。`;
    } catch (_error) {
      status.textContent = "评分提交失败了，请稍后再试。";
    }
  }

  for (const button of stars) {
    button.addEventListener("click", () => rate(Number(button.dataset.rating)));
  }
  loadSummary();
})();
