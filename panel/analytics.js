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


  function renderTimeline(timeline) {
    const container = $("timeline-chart");
    container.replaceChildren();
    const items = (timeline || []).slice(-30);
    if (!items.length) {
      container.textContent = "Пока нет данных для временной шкалы.";
      return;
    }
    const svgNs = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNs, "svg");
    const width = 760, height = 220;
    const left = 42, top = 16, plotWidth = 700, plotHeight = 150;
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Количество результатов по дням");
    const maxCount = Math.max(1, ...items.map((item) => Number(item.count) || 0));
    const slot = plotWidth / items.length;
    const barWidth = Math.max(4, Math.min(18, slot * 0.66));

    const axis = document.createElementNS(svgNs, "line");
    axis.setAttribute("x1", String(left));
    axis.setAttribute("x2", String(left + plotWidth));
    axis.setAttribute("y1", String(top + plotHeight));
    axis.setAttribute("y2", String(top + plotHeight));
    axis.setAttribute("class", "timeline-axis");
    svg.appendChild(axis);

    const labelStep = Math.max(1, Math.ceil(items.length / 7));
    items.forEach((item, index) => {
      const count = Math.max(0, Number(item.count) || 0);
      const barHeight = count / maxCount * plotHeight;
      const x = left + index * slot + (slot - barWidth) / 2;
      const y = top + plotHeight - barHeight;
      const bar = document.createElementNS(svgNs, "rect");
      bar.setAttribute("x", String(x));
      bar.setAttribute("y", String(y));
      bar.setAttribute("width", String(barWidth));
      bar.setAttribute("height", String(Math.max(0, barHeight)));
      bar.setAttribute("rx", "2");
      bar.setAttribute("class", "timeline-bar");
      const title = document.createElementNS(svgNs, "title");
      title.textContent = `${item.date}: ${count} результатов`;
      bar.appendChild(title);
      svg.appendChild(bar);

      if (index % labelStep === 0 || index === items.length - 1) {
        const label = document.createElementNS(svgNs, "text");
        label.setAttribute("x", String(left + index * slot + slot / 2));
        label.setAttribute("y", String(top + plotHeight + 20));
        label.setAttribute("text-anchor", "middle");
        label.setAttribute("class", "timeline-label");
        label.textContent = String(item.date || "").slice(5);
        svg.appendChild(label);
      }
    });
    container.appendChild(svg);
  }

  function renderModuleStats(byModule) {
    const body = $("module-body");
    body.replaceChildren();
    const entries = Object.entries(byModule || {}).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    for (const [moduleName, count] of entries) {
      const row = document.createElement("tr");
      const name = document.createElement("td");
      name.textContent = moduleName;
      const total = document.createElement("td");
      total.textContent = String(count);
      row.append(name, total);
      body.appendChild(row);
    }
    if (!entries.length) {
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = 2;
      cell.textContent = "Пока нет результатов.";
      row.appendChild(cell);
      body.appendChild(row);
    }
  }

  function renderEntityGraph(graph) {
    const container = $("entity-graph");
    container.replaceChildren();
    const nodes = (graph.nodes || []).slice(0, 40);
    if (!nodes.length) {
      container.textContent = "Пока нет идентификаторов для построения графа.";
      return;
    }

    const types = [...new Set(nodes.map((node) => node.type))].sort();
    const groups = types.map((type) => nodes.filter((node) => node.type === type));
    const positions = new Map();
    const columnWidth = 250;
    const rowHeight = 88;
    const nodeWidth = 190;
    const nodeHeight = 56;
    const width = Math.max(680, types.length * columnWidth + 40);
    const maxRows = Math.max(...groups.map((items) => items.length));
    const height = Math.max(190, maxRows * rowHeight + 54);
    groups.forEach((items, column) => {
      items.forEach((node, row) => {
        positions.set(node.id, {
          x: 20 + column * columnWidth,
          y: 24 + row * rowHeight,
        });
      });
    });

    const svgNs = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNs, "svg");
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Связи между явно указанными идентификаторами");
    const defs = document.createElementNS(svgNs, "defs");
    const marker = document.createElementNS(svgNs, "marker");
    marker.setAttribute("id", "entity-arrow");
    marker.setAttribute("viewBox", "0 0 10 10");
    marker.setAttribute("refX", "8");
    marker.setAttribute("refY", "5");
    marker.setAttribute("markerWidth", "6");
    marker.setAttribute("markerHeight", "6");
    marker.setAttribute("orient", "auto-start-reverse");
    const arrow = document.createElementNS(svgNs, "path");
    arrow.setAttribute("d", "M 0 0 L 10 5 L 0 10 z");
    arrow.setAttribute("fill", "#71849a");
    marker.appendChild(arrow);
    defs.appendChild(marker);
    svg.appendChild(defs);

    const visibleIds = new Set(nodes.map((node) => node.id));
    for (const edge of (graph.edges || []).slice(0, 80)) {
      const source = positions.get(edge.source);
      const target = positions.get(edge.target);
      if (!source || !target || !visibleIds.has(edge.source) || !visibleIds.has(edge.target)) continue;
      const path = document.createElementNS(svgNs, "path");
      let x1, x2, control1, control2;
      const y1 = source.y + nodeHeight / 2;
      const y2 = target.y + nodeHeight / 2;
      if (source.x < target.x) {
        x1 = source.x + nodeWidth;
        x2 = target.x;
        control1 = x1 + 42;
        control2 = x2 - 42;
      } else if (source.x > target.x) {
        x1 = source.x;
        x2 = target.x + nodeWidth;
        control1 = x1 - 42;
        control2 = x2 + 42;
      } else {
        x1 = source.x + nodeWidth / 2;
        x2 = target.x + nodeWidth / 2;
        const side = source.y <= target.y ? 1 : -1;
        control1 = x1 + side * 90;
        control2 = x2 + side * 90;
      }
      path.setAttribute("d", `M ${x1} ${y1} C ${control1} ${y1}, ${control2} ${y2}, ${x2} ${y2}`);
      path.setAttribute("class", "graph-edge");
      path.setAttribute("marker-end", "url(#entity-arrow)");
      const title = document.createElementNS(svgNs, "title");
      title.textContent = edge.type || "Связь";
      path.appendChild(title);
      svg.appendChild(path);
    }

    for (const node of nodes) {
      const position = positions.get(node.id);
      const group = document.createElementNS(svgNs, "g");
      group.setAttribute("transform", `translate(${position.x} ${position.y})`);
      const rect = document.createElementNS(svgNs, "rect");
      rect.setAttribute("width", String(nodeWidth));
      rect.setAttribute("height", String(nodeHeight));
      rect.setAttribute("rx", "8");
      rect.setAttribute("class", "graph-node");
      group.appendChild(rect);

      const typeLabel = document.createElementNS(svgNs, "text");
      typeLabel.setAttribute("x", "10");
      typeLabel.setAttribute("y", "19");
      typeLabel.setAttribute("class", "graph-type");
      typeLabel.textContent = node.type;
      group.appendChild(typeLabel);

      const valueLabel = document.createElementNS(svgNs, "text");
      valueLabel.setAttribute("x", "10");
      valueLabel.setAttribute("y", "40");
      valueLabel.setAttribute("class", "graph-value");
      const value = String(node.value || "");
      valueLabel.textContent = value.length > 27 ? value.slice(0, 24) + "…" : value;
      group.appendChild(valueLabel);

      const title = document.createElementNS(svgNs, "title");
      title.textContent = `${node.type}: ${value} · наблюдений: ${(node.observations || []).length}`;
      group.appendChild(title);
      svg.appendChild(group);
    }

    container.appendChild(svg);
    if ((graph.node_count || 0) > nodes.length || (graph.edge_count || 0) > 80) {
      const note = document.createElement("p");
      note.className = "analytics-muted";
      note.textContent = `На схеме показаны первые ${nodes.length} идентификаторов и не более 80 связей. Полный список доступен в таблицах ниже.`;
      container.appendChild(note);
    }
  }

  async function loadOverview() {
    const response = await api("/api/v2/analytics/overview");
    const data = await response.json();
    $("total-results").textContent = data.total_available ?? data.total;
    $("success-results").textContent = data.by_status.success || 0;
    $("partial-results").textContent = data.by_status.partial || 0;
    $("failed-results").textContent = data.by_status.failed || 0;
    renderTimeline(data.timeline || []);
    renderModuleStats(data.by_module || {});
    const graph = data.entity_graph || { nodes: [], edges: [], node_count: 0, edge_count: 0 };
    $("graph-summary").textContent = `Идентификаторов: ${graph.node_count} · Явных связей: ${graph.edge_count}${data.truncated ? " · граф ограничен первыми 10 000 результатов" : ""}`;
    renderEntityGraph(graph);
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
  function renderComparison(data) {
    const container = $("comparison-output");
    container.replaceChildren();
    const summary = document.createElement("p");
    summary.textContent = `Слева: ${data.left_count} · справа: ${data.right_count} · добавлено: ${data.added_count} · исчезло: ${data.removed_count} · без изменений: ${data.unchanged_count}`;
    container.appendChild(summary);

    const groups = [
      ["Добавлены", data.added || []],
      ["Исчезли", data.removed || []],
      ["Без изменений", data.unchanged || []],
    ];
    for (const [title, items] of groups) {
      if (!items.length) continue;
      const section = document.createElement("section");
      const heading = document.createElement("h3");
      heading.textContent = title;
      section.appendChild(heading);
      const table = document.createElement("table");
      table.className = "analytics-table";
      const thead = document.createElement("thead");
      const headerRow = document.createElement("tr");
      for (const label of ["Тип цели", "Цель", "Модуль"]) {
        const cell = document.createElement("th");
        cell.textContent = label;
        headerRow.appendChild(cell);
      }
      thead.appendChild(headerRow);
      table.appendChild(thead);
      const tbody = document.createElement("tbody");
      for (const item of items.slice(0, 100)) {
        const row = document.createElement("tr");
        for (const value of [item.target_type, item.target, item.module]) {
          const cell = document.createElement("td");
          cell.textContent = value;
          row.appendChild(cell);
        }
        tbody.appendChild(row);
      }
      table.appendChild(tbody);
      section.appendChild(table);
      if (items.length > 100) {
        const note = document.createElement("p");
        note.className = "analytics-muted";
        note.textContent = `Показаны первые 100 из ${items.length} записей этой группы.`;
        section.appendChild(note);
      }
      container.appendChild(section);
    }
    if (data.truncated) {
      const note = document.createElement("p");
      note.className = "analytics-muted";
      note.textContent = "Сравнение ограничено первыми 10 000 результатами каждой задачи.";
      container.appendChild(note);
    }
    if (!data.added_count && !data.removed_count && !data.unchanged_count) {
      const empty = document.createElement("p");
      empty.textContent = "Нет результатов для сравнения.";
      container.appendChild(empty);
    }
  }

  $("compare-tasks").addEventListener("click", async () => {
    try {
      const left = $("left-task").value.trim(), right = $("right-task").value.trim();
      if (!left || !right) throw new Error("Нужно указать оба Task ID.");
      const params = new URLSearchParams({ left_task_id: left, right_task_id: right });
      const response = await api(`/api/v2/analytics/compare?${params}`);
      renderComparison(await response.json());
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