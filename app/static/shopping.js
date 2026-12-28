(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const loading = $("shoppingLoading");
  const errorBox = $("shoppingError");
  const errorText = $("shoppingErrorText");
  const page = $("shoppingPage");
  const form = $("shoppingForm");
  const status = $("shoppingStatus");
  const list = $("shoppingList");
  const empty = $("shoppingEmpty");
  const count = $("shoppingCount");

  function readError(data, fallback) {
    if (data && typeof data.detail === "string") return data.detail;
    if (data && Array.isArray(data.detail)) {
      return data.detail.map((item) => item.msg || String(item)).join("；");
    }
    if (data && data.message) return data.message;
    return fallback;
  }

  async function api(path, options = {}) {
    const headers = { Accept: "application/json", ...(options.headers || {}) };
    if (options.body) headers["Content-Type"] = "application/json";
    const response = await fetch(path, { ...options, headers });
    let data = null;
    try { data = await response.json(); } catch (_error) { data = null; }
    if (response.status === 401) throw new Error("请先在聊天页登录，再回来管理购物清单。");
    if (!response.ok) throw new Error(readError(data, "操作失败了，请稍后再试。"));
    return response.status === 204 ? null : data;
  }

  function metaText(item) {
    return [item.quantity, item.unit].filter(Boolean).join(" ");
  }

  function render(items) {
    list.replaceChildren();
    empty.hidden = items.length > 0;
    const pending = items.filter((item) => !item.done).length;
    count.textContent = `待买 ${pending} 项 · 已买 ${items.length - pending} 项`;
    for (const item of items) {
      const li = document.createElement("li");
      li.className = "shopping-row" + (item.done ? " done" : "");
      li.dataset.id = String(item.id);

      const label = document.createElement("label");
      const check = document.createElement("input");
      check.type = "checkbox";
      check.checked = Boolean(item.done);
      check.id = `shopping-done-${item.id}`;
      const name = document.createElement("span");
      name.className = "shopping-name";
      name.textContent = item.name;
      const meta = document.createElement("span");
      meta.className = "shopping-meta";
      meta.textContent = metaText(item);
      label.append(check, name, meta);
      li.appendChild(label);

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "ghost-button";
      remove.textContent = "删除";
      remove.setAttribute("aria-label", `删除 ${item.name}`);
      remove.addEventListener("click", () => removeItem(item, remove));
      li.appendChild(remove);

      check.addEventListener("change", () => toggleItem(item, check));
      list.appendChild(li);
    }
  }

  async function load() {
    loading.hidden = false;
    errorBox.hidden = true;
    page.hidden = true;
    try {
      const data = await api("/api/shopping/items");
      render(data.items || []);
      loading.hidden = true;
      page.hidden = false;
    } catch (error) {
      loading.hidden = true;
      page.hidden = true;
      errorBox.hidden = false;
      errorText.textContent = error.message || "购物清单加载失败了，请稍后再试。";
    }
  }

  async function toggleItem(item, check) {
    check.disabled = true;
    try {
      await api("/api/shopping/items/" + encodeURIComponent(item.id), {
        method: "PATCH",
        body: JSON.stringify({ done: check.checked }),
      });
      status.textContent = check.checked
        ? `已买到「${item.name}」。`
        : `「${item.name}」又放回待买了。`;
      await load();
    } catch (error) {
      check.checked = !check.checked;
      check.disabled = false;
      status.textContent = error.message || "保存失败了，请稍后再试。";
    }
  }

  async function removeItem(item, button) {
    if (!window.confirm(`从清单删除「${item.name}」？`)) return;
    button.disabled = true;
    try {
      await api("/api/shopping/items/" + encodeURIComponent(item.id), { method: "DELETE" });
      status.textContent = `已从清单删除「${item.name}」。`;
      await load();
    } catch (error) {
      button.disabled = false;
      status.textContent = error.message || "删除失败了，请稍后再试。";
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = $("shoppingName").value.trim();
    if (!name) {
      status.textContent = "请填写食材名。";
      return;
    }
    const payload = { name };
    const quantity = $("shoppingQuantity").value.trim();
    const unit = $("shoppingUnit").value.trim();
    if (quantity) payload.quantity = quantity;
    if (unit) payload.unit = unit;
    $("shoppingSubmit").disabled = true;
    try {
      const item = await api("/api/shopping/items", { method: "POST", body: JSON.stringify(payload) });
      status.textContent = `已加入清单：${item.name}`;
      form.reset();
      await load();
    } catch (error) {
      status.textContent = error.message || "添加失败了，请稍后再试。";
    } finally {
      $("shoppingSubmit").disabled = false;
    }
  });

  $("shoppingRetryBtn").addEventListener("click", load);
  load();
})();
