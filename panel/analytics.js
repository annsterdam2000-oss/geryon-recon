(() => {
  "use strict";
  let token = localStorage.getItem("geryon_api_key");
  const PAGE_SIZE = 100;
  const RESULT_STATUS_LABELS = { success: "Успешно", partial: "Частично", failed: "Ошибка" };
  const AGENT_STATUS_LABELS = { online: "В сети", offline: "Не в сети" };
  let resultOffset = 0;
  let resultTotal = 0;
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
    $("total-results").textContent = data.total_available ?? data.total;
    $("success-results").textContent = data.by_status.success || 0;
    $("partial-results").textContent = data.by_status.partial || 0;
    $("failed-results").textContent = data.by_status.failed || 0;
    const graph = data.entity_graph || { nodes: [], edges: [], node_count: 0, edge_count: 0 };
    $("graph-summary").textContent = `Идентификаторов: ${graph.node_count} · Явных связей: ${graph.edge_count}${data.truncated ? " · граф ограничен первыми 10 000 результатами" : ""}`;
    const entityBody = $("entity-body"); entityBody.replaceChildren();
    for (const node of graph.nodes) {
      const row = document.createElement("tr");
      for (const value of [node.type, node.value, node.observations.length]) {
        const cell = document.createElement("td"); cell.textContent = value; row.appendChild(cell);
      }
      entityBody.appendChild(row);
    }
    const relationBody = $("relation-body"); relationBody.replaceChildren();
    const nodeLabels = new Map(graph.nodes.map(node => [node.id, `${node.type}: ${node.value}`]));
    for (const edge of graph.edges) {
      const row = document.createElement("tr");
      for (const value of [edge.type, nodeLabels.get(edge.source) || edge.source, nodeLabels.get(edge.target) || edge.target]) {
        const cell = document.createElement("td"); cell.textContent = value; row.appendChild(cell);
      }
      relationBody.appendChild(row);
    }
  }
  async function loadAgents() {
    const response = await api("/api/v2/agents");
    const agents = await response.json();
    const body = $("agents-body"); body.replaceChildren();
    for (const agent of agents) {
      const row = document.createElement("tr");
      const moduleText = Object.entries(agent.modules || {})
        .map(([name, version]) => `${name} (${version})`).join(", ");
      const values = [
        `${agent.agent_name} · ${agent.hostname}`,
        AGENT_STATUS_LABELS[agent.status] || agent.status,
        `протокол ${agent.protocol_version} · версия ${agent.agent_version}`,
        moduleText || "—",
        agent.current_task || "—",
      ];
      for (const value of values) {
        const cell = document.createElement("td");
        cell.textContent = value;
        row.appendChild(cell);
      }
      body.appendChild(row);
    }
    $("agents-meta").textContent = `Агентов: ${agents.length} · версии модулей сверяются с серверным каталогом.`;
  }
  async function loadResults() {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(resultOffset) });
    for (const [id, key] of [["filter-task","task_id"],["filter-module","module"],["filter-status","status"],["filter-target","target"]]) {
      const value = $(id).value.trim(); if (value) params.set(key, value);
    }
    const response = await api(`/api/v2/results?${params}`);
    const data = await response.json();
    resultTotal = data.total;
    const body = $("results-body"); body.replaceChildren();
    for (const item of data.items) {
      const row = document.createElement("tr");
      const values = [item.created_at, item.module, RESULT_STATUS_LABELS[item.status] || item.status, `${item.target.type}: ${item.target.value}`, JSON.stringify(item.data)];
      for (const value of values) { const cell = document.createElement("td"); cell.textContent = value; row.appendChild(cell); }
      body.appendChild(row);
    }
    const first = resultTotal === 0 ? 0 : resultOffset + 1;
    const last = resultOffset + data.count;
    $("results-meta").textContent = `Показано ${first}–${last} из ${resultTotal}.`;
    $("results-prev").disabled = resultOffset === 0;
    $("results-next").disabled = resultOffset + PAGE_SIZE >= resultTotal;
  }
  $("apply-filter").addEventListener("click", () => {
    resultOffset = 0;
    loadResults().catch(showError);
  });
  $("results-prev").addEventListener("click", () => {
    resultOffset = Math.max(0, resultOffset - PAGE_SIZE);
    loadResults().catch(showError);
  });
  $("results-next").addEventListener("click", () => {
    if (resultOffset + PAGE_SIZE < resultTotal) resultOffset += PAGE_SIZE;
    loadResults().catch(showError);
  });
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
      link.download = `geryon-${task}.${format}`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1500);
    } catch (error) { showError(error); }
  }));
  Promise.all([loadOverview(), loadResults(), loadAgents()]).catch(showError);
})();