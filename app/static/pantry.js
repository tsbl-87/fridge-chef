(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const loading = $("pantryLoading");
  const errorBox = $("pantryError");
  const errorText = $("pantryErrorText");
  const page = $("pantryPage");
  const form = $("pantryForm");
  const status = $("pantryStatus");
  const list = $("pantryList");
  const empty = $("pantryEmpty");
  const count = $("pantryCount");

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
    if (response.status === 401) {
      throw new Error("请先在聊天页登录，再回来管理冰箱。");
    }
    if (!response.ok) throw new Error(readError(data, "操作失败了，请稍后再试。"));
    return response.status === 204 ? null : data;
  }

  function localDate() {
    const now = new Date();
    const month = String(now.getMonth() + 1).padStart(2, "0");
    const day = String(now.getDate()).padStart(2, "0");
    return `${now.getFullYear()}-${month}-${day}`;
  }

  function daysUntil(value) {
    const start = new Date(localDate() + "T00:00:00");
    const end = new Date(value + "T00:00:00");
    return Math.round((end - start) / 86400000);
  }

  function itemField(labelText, id, input) {
    const label = document.createElement("label");
    label.htmlFor = id;
    label.textContent = labelText;
    const wrapper = document.createElement("div");
    wrapper.className = "field";
    wrapper.append(label, input);
    return wrapper;
  }

  function render(items) {
    list.replaceChildren();
    empty.hidden = items.length > 0;
    count.textContent = `共 ${items.length} 件`;
    for (const item of items) {
      const li = document.createElement("li");
      li.className = "pantry-item";
      li.dataset.id = String(item.id);

      const title = document.createElement("h3");
      title.className = "pantry-item-title";
      const name = document.createElement("span");
      name.textContent = item.name;
      title.appendChild(name);
      if (item.expires_at) {
        const left = daysUntil(item.expires_at);
        const badge = document.createElement("span");
        badge.className = "pantry-badge" + (left < 0 ? " expired" : "");
        badge.textContent = left < 0 ? "已过期" : left <= 3 ? `${left} 天内到期` : `${item.expires_at} 到期`;
        title.appendChild(badge);
      }
      li.appendChild(title);

      const qty = document.createElement("input");
      qty.id = `pantry-qty-${item.id}`;
      qty.type = "number";
      qty.min = "0.1";
      qty.step = "0.1";
      qty.value = String(item.quantity);
      li.appendChild(itemField("数量", qty.id, qty));

      const unit = document.createElement("input");
      unit.id = `pantry-unit-${item.id}`;
      unit.type = "text";
      unit.maxLength = 20;
      unit.value = item.unit || "份";
      li.appendChild(itemField("单位", unit.id, unit));

      const expires = document.createElement("input");
      expires.id = `pantry-expires-${item.id}`;
      expires.type = "date";
      expires.value = item.expires_at || "";
      li.appendChild(itemField("到期日", expires.id, expires));

      const actions = document.createElement("div");
      actions.className = "pantry-actions";
      const save = document.createElement("button");
      save.type = "button";
      save.className = "ghost-button";
      save.textContent = "保存";
      save.dataset.action = "save";
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "ghost-button";
      remove.textContent = "删除";
      remove.dataset.action = "delete";
      actions.append(save, remove);
      li.appendChild(actions);

      save.addEventListener("click", () => saveItem(item.id, qty, unit, expires, save));
      remove.addEventListener("click", () => removeItem(item, remove));
      list.appendChild(li);
    }
  }

  async function load() {
    loading.hidden = false;
    errorBox.hidden = true;
    page.hidden = true;
    try {
      const items = await api("/api/pantry/items");
      render(items || []);
      loading.hidden = true;
      page.hidden = false;
    } catch (error) {
      loading.hidden = true;
      page.hidden = true;
      errorBox.hidden = false;
      errorText.textContent = error.message || "冰箱加载失败了，请稍后再试。";
    }
  }

  async function saveItem(id, qtyInput, unitInput, expiresInput, button) {
    const quantity = Number(qtyInput.value);
    const unit = unitInput.value.trim();
    if (!Number.isFinite(quantity) || quantity < 0.1) {
      status.textContent = "数量要大于 0。";
      return;
    }
    if (!unit) {
      status.textContent = "单位不能为空。";
      return;
    }
    button.disabled = true;
    try {
      await api("/api/pantry/items/" + encodeURIComponent(id), {
        method: "PATCH",
        body: JSON.stringify({ quantity, unit, expires_at: expiresInput.value || null }),
      });
      status.textContent = "已保存食材。";
      await load();
    } catch (error) {
      status.textContent = error.message || "保存失败了，请稍后再试。";
      button.disabled = false;
    }
  }

  async function removeItem(item, button) {
    if (!window.confirm(`从冰箱删除「${item.name}」？`)) return;
    button.disabled = true;
    try {
      await api("/api/pantry/items/" + encodeURIComponent(item.id), { method: "DELETE" });
      status.textContent = `已从冰箱删除「${item.name}」。`;
      await load();
    } catch (error) {
      status.textContent = error.message || "删除失败了，请稍后再试。";
      button.disabled = false;
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = $("pantryName").value.trim();
    const quantity = Number($("pantryQuantity").value);
    const unit = $("pantryUnit").value.trim() || "份";
    const expires = $("pantryExpires").value;
    if (!name) {
      status.textContent = "请填写食材名。";
      return;
    }
    if (!Number.isFinite(quantity) || quantity < 0.1) {
      status.textContent = "数量要大于 0。";
      return;
    }
    const payload = { name, quantity, unit };
    if (expires) payload.expires_at = expires;
    $("pantrySubmit").disabled = true;
    try {
      const item = await api("/api/pantry/items", { method: "POST", body: JSON.stringify(payload) });
      status.textContent = `已放进冰箱：${item.name}`;
      form.reset();
      $("pantryQuantity").value = "1";
      $("pantryUnit").value = "份";
      await load();
    } catch (error) {
      status.textContent = error.message || "添加失败了，请稍后再试。";
    } finally {
      $("pantrySubmit").disabled = false;
    }
  });

  $("retryBtn").addEventListener("click", load);
  load();
})();
