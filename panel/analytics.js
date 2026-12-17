(() => {
  "use strict";
  let token = localStorage.getItem("geryon_api_key");
  if (!token) token = prompt("Введите API-ключ Geryon:");
  if (!token) { document.body.innerHTML = "<p>Доступ запрещён. Обновите страницу и введите ключ.</p>"; return; }
  localStorage.setItem("geryon_api_key", token);
  const $ = (id) => document.getElementById(id);
  const errorBox = $("analytics-error");
  async function api(path) {
    const response = await fetch(path, { headers: { "X-API-Key": token } });
    if (!response.ok) throw new Error((await response.text()) || `HTTP ${response.status}`);
    return response;
  }
  function showError(error) { errorBox.textContent = error.message || String(error); }
  async function loadOverview() {
    const response = await api("/api/v2/analytics/overview");
    const data = await response.json();
    $("total-results").textContent = data.total;
    $("success-results").textContent = data.by_status.success || 0;
    $("partial-results").textContent = data.by_status.partial || 0;
    $("failed-results").textContent = data.by_status.failed || 0;
  }
  async function loadResults() {
    const params = new URLSearchParams({ limit: "100", offset: "0" });
    for (const [id, key] of [["filter-task","task_id"],["filter-module","module"],["filter-status","status"],["filter-target","target"]]) {
      const value = $(id).value.trim(); if (value) params.set(key, value);
    }
    const response = await api(`/api/v2/results?${params}`);
    const data = await response.json();
    const body = $("results-body"); body.replaceChildren();
    for (const item of data.items) {
      const row = document.createElement("tr");
      const values = [item.created_at, item.module, item.status, `${item.target.type}: ${item.target.value}`, JSON.stringify(item.data)];
      for (const value of values) { const cell = document.createElement("td"); cell.textContent = value; row.appendChild(cell); }
      body.appendChild(row);
    }
    $("results-meta").textContent = `Показано ${data.count} из ${data.total}.`;
  }
  $("apply-filter").addEventListener("click", () => Promise.all([loadResults()]).catch(showError));
  $("compare-tasks").addEventListener("click", async () => {
    try {
      const left = $("left-task").value.trim(), right = $("right-task").value.trim();
      if (!left || !right) throw new Error("Нужно указать оба Task ID.");
      const params = new URLSearchParams({ left_task_id: left, right_task_id: right });
      const response = await api(`/api/v2/analytics/compare?${params}`);
      $("comparison-output").textContent = JSON.stringify(await response.json(), null, 2);
    } catch (error) { showError(error); }
  });
  document.querySelectorAll("[data-format]").forEach((button) => button.addEventListener("click", async () => {
    try {
      const task = $("report-task").value.trim();
      if (!task) throw new Error("Укажи Task ID для отчёта.");
      const format = button.dataset.format;
      const response = await api(`/api/v2/reports/${encodeURIComponent(task)}?format=${format}`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a"); link.href = url;
      link.download = `geryon-${task}.${format}`; link.click(); URL.revokeObjectURL(url);
    } catch (error) { showError(error); }
  }));
  Promise.all([loadOverview(), loadResults()]).catch(showError);
})();