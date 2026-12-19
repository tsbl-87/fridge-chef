(() => {
  "use strict";

  const button = document.getElementById("shoppingMissingBtn");
  const status = document.getElementById("shoppingMissingStatus");
  if (!button || !status) return;
  const match = window.location.pathname.match(/\/ui\/recipe\/(\d+)\/?$/);
  if (!match) return;
  const recipeId = match[1];

  button.addEventListener("click", async () => {
    button.disabled = true;
    status.textContent = "正在看还缺什么…";
    try {
      const response = await fetch(
        "/api/shopping/from-recipe/" + encodeURIComponent(recipeId),
        { method: "POST" }
      );
      let data = null;
      try { data = await response.json(); } catch (_error) { data = null; }
      if (response.status === 401) {
        status.textContent = "请先在聊天页登录，再回来加缺料。";
        return;
      }
      if (!response.ok) {
        status.textContent = (data && typeof data.detail === "string")
          ? data.detail
          : "加入购物清单失败了，请稍后再试。";
        return;
      }
      if (data.count > 0) {
        const names = (data.items || []).map((item) => item.name).join("、");
        status.textContent = `已把 ${data.count} 项缺的食材加入购物清单：${names}`;
      } else {
        status.textContent = "没有缺的食材，或者购物清单里已经有了。";
      }
    } catch (_error) {
      status.textContent = "加入购物清单失败了，请稍后再试。";
    } finally {
      button.disabled = false;
    }
  });
})();
