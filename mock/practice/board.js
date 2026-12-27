"use strict";

const practiceBoard = (() => {
  const rounds = new Map();
  let activeKey = null;
  let activeTool = "pen";
  let drag = null;

  const el = (name, attrs = {}, text = "") => {
    const node = document.createElement(name);
    for (const [key, value] of Object.entries(attrs))
      node.setAttribute(key, value);
    if (text) node.textContent = text;
    return node;
  };

  const dialog = el("dialog", {
    class: "pb-dialog",
    "aria-labelledby": "pb-title",
  });
  const shell = el("div", { class: "pb-shell" });
  const heading = el("h2", { id: "pb-title" }, "Scratch whiteboard");
  const roundLabel = el("span", { class: "pb-round" });
  const close = el(
    "button",
    { class: "pb-close", type: "button", "aria-label": "Close whiteboard" },
    "Close",
  );
  const top = el("header", { class: "pb-header" });
  const titleWrap = el("div", { class: "pb-title-wrap" });
  titleWrap.append(heading, roundLabel);
  top.append(titleWrap, close);

  const question = el("p", { class: "pb-question" });
  const toolbar = el("div", {
    class: "pb-toolbar",
    role: "toolbar",
    "aria-label": "Whiteboard tools",
  });
  const toolButtons = new Map();
  const tools = [
    ["pen", "Pen"],
    ["arrow", "Arrow"],
    ["block", "Block"],
    ["label", "Label"],
  ];
  for (const [tool, label] of tools) {
    const button = el(
      "button",
      {
        type: "button",
        "data-tool": tool,
        "aria-pressed": tool === activeTool ? "true" : "false",
      },
      label,
    );
    toolButtons.set(tool, button);
    toolbar.append(button);
  }
  const labelInput = el("input", {
    class: "pb-label-input",
    type: "text",
    maxlength: "48",
    placeholder: "Label text",
    "aria-label": "Label text",
  });
  const undo = el(
    "button",
    { type: "button", "aria-label": "Undo last action" },
    "Undo",
  );
  const redo = el(
    "button",
    { type: "button", "aria-label": "Redo last action" },
    "Redo",
  );
  const clear = el(
    "button",
    { type: "button", "aria-label": "Clear whiteboard" },
    "Clear",
  );
  const historyControls = el("div", { class: "pb-history" });
  historyControls.append(undo, redo, clear);
  toolbar.append(labelInput, historyControls);

  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "pb-canvas");
  svg.setAttribute("viewBox", "0 0 1000 620");
  svg.setAttribute("role", "img");
  svg.setAttribute(
    "aria-label",
    "Drawing area. Use the selected tool to draw a flow.",
  );
  svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
  const defs = document.createElementNS("http://www.w3.org/2000/svg", "defs");
  const marker = document.createElementNS(
    "http://www.w3.org/2000/svg",
    "marker",
  );
  marker.setAttribute("id", "pb-arrowhead");
  marker.setAttribute("markerWidth", "10");
  marker.setAttribute("markerHeight", "10");
  marker.setAttribute("refX", "8");
  marker.setAttribute("refY", "5");
  marker.setAttribute("orient", "auto-start-reverse");
  marker.setAttribute("markerUnits", "strokeWidth");
  const tip = document.createElementNS("http://www.w3.org/2000/svg", "path");
  tip.setAttribute("d", "M 0 0 L 10 5 L 0 10 z");
  tip.setAttribute("fill", "currentColor");
  marker.append(tip);
  defs.append(marker);
  svg.append(defs);
  const canvasWrap = el("div", { class: "pb-canvas-wrap" });
  canvasWrap.append(svg);
  const status = el(
    "p",
    { class: "pb-status", "aria-live": "polite" },
    "Draw with the pointer, or choose a tool.",
  );
  shell.append(top, question, toolbar, canvasWrap, status);
  dialog.append(shell);
  document.body.append(dialog);

  // One SVG node per stroke. A null action clears the visible group without
  // duplicating previous drawings, so undoing a clear recovers the same nodes.
  const fresh = () => ({ actions: [], cursor: 0 });
  const state = () => rounds.get(activeKey);
  const hasShapes = (board) => board.actions[board.cursor - 1] != null;
  function controls() {
    const board = state();
    undo.disabled = !board?.cursor;
    redo.disabled = !board || board.cursor === board.actions.length;
    clear.disabled = !board || !hasShapes(board);
  }
  function render() {
    cancelDrag();
    const board = state();
    const actions = board ? board.actions.slice(0, board.cursor) : [];
    svg.replaceChildren(defs, ...actions.slice(actions.lastIndexOf(null) + 1));
    controls();
  }
  function commit(node) {
    const board = state();
    board.actions.length = board.cursor;
    board.actions.push(node);
    board.cursor++;
    if (!node) svg.replaceChildren(defs);
    controls();
  }

  function point(event) {
    const target = svg.createSVGPoint();
    target.x = event.clientX;
    target.y = event.clientY;
    const local = target.matrixTransform(svg.getScreenCTM().inverse());
    local.x = Math.max(0, Math.min(1000, local.x));
    local.y = Math.max(0, Math.min(620, local.y));
    return local;
  }
  const tags = { pen: "polyline", block: "rect", arrow: "line", label: "text" };
  function shape(kind) {
    const node = document.createElementNS(svg.namespaceURI, tags[kind]);
    node.classList.add("pb-shape", "pb-" + kind);
    if (kind === "block") node.setAttribute("rx", "9");
    if (kind === "arrow") node.setAttribute("marker-end", "url(#pb-arrowhead)");
    svg.append(node);
    return node;
  }
  function placeLabel(p) {
    const text = labelInput.value.trim();
    if (!text) {
      status.textContent =
        "Enter a short label, then tap the board to place it.";
      labelInput.focus();
      return;
    }
    const node = shape("label");
    node.textContent = text;
    const width = node.getComputedTextLength();
    if (width > 984) {
      node.setAttribute("textLength", "984");
      node.setAttribute("lengthAdjust", "spacingAndGlyphs");
    }
    node.setAttribute("x", Math.max(8, Math.min(p.x, 992 - width)));
    node.setAttribute("y", Math.max(40, Math.min(p.y, 604)));
    commit(node);
    status.textContent =
      "Label placed. Choose another tool or add another label.";
  }
  function plot(p) {
    const { kind, node, start } = drag;
    if (kind === "pen") node.points.appendItem(p);
    else if (kind === "arrow") {
      node.setAttribute("x1", start.x);
      node.setAttribute("y1", start.y);
      node.setAttribute("x2", p.x);
      node.setAttribute("y2", p.y);
    } else {
      node.setAttribute("x", Math.min(start.x, p.x));
      node.setAttribute("y", Math.min(start.y, p.y));
      node.setAttribute("width", Math.abs(p.x - start.x));
      node.setAttribute("height", Math.abs(p.y - start.y));
    }
  }
  function down(event) {
    if (!activeKey || drag || event.button !== 0 || !event.isPrimary) return;
    event.preventDefault();
    const start = point(event);
    if (activeTool === "label") return placeLabel(start);
    svg.setPointerCapture(event.pointerId);
    const node = shape(activeTool);
    node.classList.add("pb-preview");
    drag = { pointerId: event.pointerId, start, node, kind: activeTool };
    plot(start);
  }
  function cancelDrag() {
    drag?.node.remove();
    drag = null;
  }
  svg.addEventListener("pointerdown", down);
  svg.addEventListener("pointermove", (event) => {
    if (drag?.pointerId === event.pointerId) plot(point(event));
  });
  svg.addEventListener("lostpointercapture", (event) => {
    if (drag?.pointerId === event.pointerId) cancelDrag();
  });
  svg.addEventListener("pointerup", (event) => {
    if (drag?.pointerId !== event.pointerId) return;
    const { node, start, kind } = drag;
    const p = point(event);
    const dx = p.x - start.x;
    const dy = p.y - start.y;
    if (
      (kind === "arrow" && Math.hypot(dx, dy) < 8) ||
      (kind === "block" && (Math.abs(dx) < 4 || Math.abs(dy) < 4))
    ) {
      return cancelDrag();
    }
    plot(p);
    node.classList.remove("pb-preview");
    drag = null;
    commit(node);
  });
  for (const [tool, button] of toolButtons) {
    button.addEventListener("click", () => {
      activeTool = tool;
      for (const [name, item] of toolButtons)
        item.setAttribute("aria-pressed", String(name === activeTool));
      status.textContent =
        tool === "label"
          ? "Enter a short label, then tap the board to place it."
          : `${button.textContent} selected. Draw on the board.`;
    });
  }
  undo.addEventListener("click", () => {
    if (state().cursor > 0) state().cursor--;
    render();
  });
  redo.addEventListener("click", () => {
    if (state().cursor < state().actions.length) state().cursor++;
    render();
  });
  clear.addEventListener("click", () => {
    cancelDrag();
    if (hasShapes(state())) commit(null);
  });
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
  dialog.addEventListener("close", cancelDrag);

  return Object.freeze({
    open(index, promptText) {
      const key = String(index);
      if (!rounds.has(key)) {
        rounds.set(key, fresh());
        labelInput.value = "";
        toolButtons.get("pen").click();
      }
      activeKey = key;
      roundLabel.textContent = `Round ${Number.isFinite(Number(index)) ? Number(index) + 1 : key}`;
      question.textContent = String(promptText ?? "");
      question.scrollTop = 0;
      render();
      if (!dialog.open) dialog.showModal();
      close.focus();
    },
    reset() {
      rounds.clear();
      activeKey = null;
      drag = null;
      activeTool = "pen";
      for (const [name, button] of toolButtons) {
        button.setAttribute("aria-pressed", String(name === activeTool));
      }
      render();
      question.textContent = "";
      roundLabel.textContent = "";
      labelInput.value = "";
      status.textContent = "Draw with the pointer, or choose a tool.";
      if (dialog.open) dialog.close();
    },
    hasWork() {
      for (const board of rounds.values()) {
        if (hasShapes(board)) return true;
      }
      return false;
    },
  });
})();
window.practiceBoard = practiceBoard;
