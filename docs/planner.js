"use strict";

(() => {
  const storageKey = "midway.blessing-planner.v1";
  const defaultBudget = 0;
  const grades = {
    S: "高优先", A: "划算", B: "看条件", C: "低优先", "?": "待测"
  };
  const pointFormat = new Intl.NumberFormat("zh-CN");
  const points = value => `${pointFormat.format(value)} 点`;
  let state;
  let storageAvailable = true;

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function button(className, text) {
    const node = element("button", className, text);
    node.type = "button";
    return node;
  }

  function getBranches(catalog) {
    const records = catalog.records.filter(record => record.category === "blessing");
    const byId = new Map(records.map(record => [record.id, record]));
    const nextById = new Map(catalog.blessingEdges);
    const visited = new Set();
    const starts = records.filter(record => record.blessing.start)
      .sort((first, second) => first.blessing.position[1] - second.blessing.position[1]);

    const branches = starts.map(start => {
      const nodes = [];
      const costs = [0];
      for (let node = start; node && !visited.has(node.id); node = byId.get(nextById.get(node.id))) {
        visited.add(node.id);
        nodes.push(node);
        costs.push(costs.at(-1) + node.blessing.cost);
      }
      return { name: start.blessing.branch, nodes, costs };
    });
    if (!records.length || visited.size !== records.length || nextById.size !== records.length - starts.length) {
      return [];
    }
    return branches;
  }

  function getSpent(branches, lengths) {
    return branches.reduce((sum, branch, index) => sum + branch.costs[lengths[index]], 0);
  }

  function loadState(branches) {
    let raw;
    try {
      raw = localStorage.getItem(storageKey);
    } catch {
      storageAvailable = false;
    }
    let saved;
    try {
      saved = JSON.parse(raw ?? "null");
    } catch {
      // A damaged save can be replaced by the next edit.
    }
    const ids = new Set(Array.isArray(saved?.selected) ? saved.selected : []);
    const lengths = branches.map(({ nodes }) => {
      const firstMissing = nodes.findIndex(node => !ids.has(node.id));
      return firstMissing === -1 ? nodes.length : firstMissing;
    });
    const savedBudget = Number.isSafeInteger(saved?.budget) && saved.budget >= 0 ? saved.budget : defaultBudget;
    return { budget: Math.max(savedBudget, getSpent(branches, lengths)), lengths };
  }

  function saveState(branches) {
    const selected = branches.flatMap(({ nodes }, index) =>
      nodes.slice(0, state.lengths[index]).map(node => node.id)
    );
    try {
      localStorage.setItem(storageKey, JSON.stringify({ budget: state.budget, selected }));
      storageAvailable = true;
    } catch {
      storageAvailable = false;
    }
  }

  function getReview(node) {
    const review = window.MIDWAY_NODE_REVIEWS?.[node.id];
    return Object.hasOwn(grades, review?.grade) ? review : { grade: "?", reason: "暂无单点评价。" };
  }

  function gradeBadge(grade) {
    const badge = element("span", "planner-grade", grade);
    badge.dataset.grade = grade;
    badge.setAttribute("aria-hidden", "true");
    return badge;
  }

  function getEffect(node) {
    if (node.blessing.type === "luck_increase") return `运气 +${node.blessing.value}。`;
    return node.description;
  }

  function metric(parent, label, value) {
    const cell = element("div", "planner-metric");
    const number = element("dd", "", value);
    cell.append(element("dt", "", label), number);
    parent.append(cell);
    return number;
  }

  function create(catalog) {
    const section = element("section", "planner");
    section.id = "blessing-planner";
    section.setAttribute("aria-labelledby", "blessing-planner-title");
    const title = element("h2", "", "祝福配点");
    title.id = "blessing-planner-title";
    title.tabIndex = -1;
    section.append(title);

    const branches = getBranches(catalog);
    if (!branches.length) {
      section.append(element("p", "planner-muted", "无法读取祝福节点及前置关系。"));
      return section;
    }
    state ??= loadState(branches);

    const intro = element("p", "planner-muted", "选择任意节点查看实际效果、单点评价和前置花费。每条分支从左到右依次解锁。");
    const toolbar = element("div", "planner-toolbar");
    const budgetForm = element("form", "planner-budget");
    budgetForm.noValidate = true;
    const label = element("label", "", "总预算（点）");
    label.htmlFor = "blessing-budget";
    const budgetInput = element("input");
    budgetInput.id = label.htmlFor;
    budgetInput.type = "number";
    budgetInput.min = "0";
    budgetInput.step = "1";
    budgetInput.required = true;
    budgetInput.inputMode = "numeric";
    const apply = element("button", "planner-button", "更新预算");
    apply.type = "submit";
    budgetForm.append(label, budgetInput, apply);

    const totals = element("dl", "planner-totals");
    const spentDisplay = metric(totals, "已用");
    const remainingDisplay = metric(totals, "剩余");
    const actions = element("div", "planner-actions");
    const clear = button("planner-button", "清空配点");
    actions.append(clear);
    toolbar.append(budgetForm, totals, actions);

    const feedback = element("p", "planner-feedback");
    feedback.id = "blessing-planner-feedback";
    feedback.setAttribute("role", "status");
    budgetInput.setAttribute("aria-describedby", feedback.id);
    const storageNote = element("p", "planner-muted planner-storage");

    const legend = element("ul", "planner-legend");
    legend.setAttribute("aria-label", "节点评级说明");
    for (const [grade, caption] of Object.entries(grades)) {
      const item = element("li");
      const badge = gradeBadge(grade);
      badge.removeAttribute("aria-hidden");
      item.append(badge, element("span", "", caption));
      legend.append(item);
    }

    const board = element("div", "planner-board");
    const dialog = element("dialog", "planner-dialog");
    dialog.setAttribute("aria-labelledby", "blessing-detail-title");
    const detail = element("div", "planner-detail");
    const close = button("planner-button planner-close", "关闭");
    close.addEventListener("click", () => dialog.close());
    dialog.append(close, detail);

    const rows = branches.map((branch, branchIndex) => {
      const row = element("div", "planner-branch");
      const header = element("div", "planner-branch-heading");
      const count = element("span", "planner-branch-count");
      const branchTitle = element("h3", "", branch.name);
      branchTitle.id = `blessing-branch-${branchIndex}`;
      header.append(branchTitle, count);
      const list = element("ol", "planner-branch-nodes");
      list.setAttribute("aria-labelledby", branchTitle.id);
      const controls = branch.nodes.map((node, index) => {
        const { grade } = getReview(node);
        const cell = element("li", "planner-cell");
        const control = button("planner-node");
        control.dataset.nodeId = node.id;
        control.setAttribute("aria-haspopup", "dialog");
        const info = element("span", "planner-node-info");
        const marker = element("span", "planner-node-marker", index + 1);
        marker.setAttribute("aria-hidden", "true");
        info.append(marker, element("span", "", points(node.blessing.cost)));
        control.append(info, element("span", "planner-node-name", node.title), gradeBadge(grade));
        control.addEventListener("click", () => openNode(branchIndex, index));
        cell.append(control);
        list.append(cell);
        return { cell, control, marker, grade };
      });
      row.append(header, list);
      board.append(row);
      return { count, controls };
    });

    function refresh() {
      const spent = getSpent(branches, state.lengths);
      budgetInput.value = state.budget;
      budgetInput.removeAttribute("aria-invalid");
      spentDisplay.textContent = points(spent);
      remainingDisplay.textContent = points(state.budget - spent);
      clear.disabled = !spent;
      storageNote.textContent = storageAvailable ? "配点保存在此浏览器。" : "浏览器无法保存配点，刷新页面后会丢失。";
      rows.forEach(({ count, controls }, branchIndex) => {
        const { name, nodes } = branches[branchIndex];
        const active = state.lengths[branchIndex];
        count.textContent = `${active} / ${nodes.length}`;
        controls.forEach(({ cell, control, marker, grade }, index) => {
          const node = nodes[index];
          const selected = index < active;
          cell.classList.toggle("is-selected", selected);
          marker.textContent = selected ? "✓" : index + 1;
          const gradeLabel = grade === "?" ? grades[grade] : `${grade} 级`;
          control.setAttribute("aria-label", `${name}第 ${index + 1} 格，${node.title}，${points(node.blessing.cost)}，${gradeLabel}，${selected ? "已点" : "未点"}`);
        });
      });
    }

    function commit(message) {
      saveState(branches);
      refresh();
      feedback.textContent = message;
    }

    budgetForm.addEventListener("submit", event => {
      event.preventDefault();
      const budget = budgetInput.valueAsNumber;
      const spent = getSpent(branches, state.lengths);
      if (!Number.isSafeInteger(budget) || budget < spent) {
        feedback.textContent = !Number.isSafeInteger(budget) || budget < 0
          ? "请输入大于或等于 0 的整数预算。"
          : `当前已用 ${points(spent)}，请先退点再降低预算。`;
        budgetInput.setAttribute("aria-invalid", "true");
        budgetInput.focus();
        return;
      }
      state.budget = budget;
      commit(`预算已更新为 ${points(budget)}。`);
    });

    clear.addEventListener("click", () => {
      state.lengths = branches.map(() => 0);
      budgetInput.focus();
      commit("已清空全部配点。");
    });

    function openNode(branchIndex, index) {
      const { name, nodes, costs } = branches[branchIndex];
      const node = nodes[index];
      const active = state.lengths[branchIndex];
      const selected = index < active;
      const first = Math.min(index, active);
      const last = Math.max(index + 1, active);
      const change = costs[last] - costs[first];
      const remaining = state.budget - getSpent(branches, state.lengths);
      const { grade, reason } = getReview(node);

      const context = element("p", "planner-muted", `${name} · 第 ${index + 1} 格 · ${selected ? "已点" : "未点"}`);
      const nodeTitle = element("h2", "", node.title);
      nodeTitle.id = "blessing-detail-title";
      nodeTitle.tabIndex = -1;
      const effect = element("p", "planner-effect", getEffect(node));
      const review = element("div", "planner-review");
      const verdict = element("p", "planner-verdict");
      const badge = gradeBadge(grade);
      badge.removeAttribute("aria-hidden");
      verdict.append(badge, element("strong", "", `单点评价 · ${grades[grade]}`));
      review.append(verdict, element("p", "", reason));

      const costsTable = element("dl", "planner-costs");
      metric(costsTable, "本节点", points(node.blessing.cost));
      metric(costsTable, "从起点累计", points(costs[index + 1]));
      metric(costsTable, selected ? "本次返还" : "本次所需", points(change));

      const path = element("div", "planner-path");
      const pathHeading = element("h3", "", selected ? "本次退还的节点" : "本次购买的节点");
      const pathList = element("ol", "planner-path-list");
      for (let step = first; step < last; step++) {
        pathList.append(element("li", "", `第 ${step + 1} 格 · ${nodes[step].title}（${points(nodes[step].blessing.cost)}）`));
      }
      path.append(pathHeading);
      if (selected && last > index + 1) {
        path.append(element("p", "planner-muted", "退点时，本分支已点的后续节点也会一并退还。"));
      }
      if (!selected && first < index) {
        path.append(element("p", "planner-muted", "购买时会补齐未点的前置节点。"));
      }
      path.append(pathList);

      const dialogActions = element("div", "planner-dialog-actions");
      const primary = button("planner-button planner-primary", selected ? `退还 ${points(change)}` : `购买 · ${points(change)}`);
      primary.disabled = !selected && change > remaining;
      primary.addEventListener("click", () => {
        state.lengths[branchIndex] = selected ? index : index + 1;
        dialog.close();
        commit(selected ? `已退还 ${last - first} 个节点，返还 ${points(change)}。`
          : `已购买 ${last - first} 个节点，花费 ${points(change)}。`);
      });
      const affordability = selected || change <= remaining
        ? `当前剩余 ${points(remaining)}` : `当前剩余 ${points(remaining)}，还差 ${points(change - remaining)}`;
      dialogActions.append(primary, element("p", "planner-muted", affordability));

      detail.replaceChildren(context, nodeTitle, effect, review, costsTable, path, dialogActions);
      dialog.showModal();
      dialog.scrollTop = 0;
      nodeTitle.focus({ preventScroll: true });
    }

    section.append(intro, toolbar, feedback, storageNote, legend, board, dialog);
    refresh();
    return section;
  }

  window.MIDWAY_PLANNER = { create };
})();
