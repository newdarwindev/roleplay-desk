"use strict";
// Each execution is a distinct Strix PTY. There is deliberately no shell input.
window.exampleTerminal = (() => {
  const shelf = document.getElementById("terminals");
  const panes = document.getElementById("consoles");
  const tabs = document.getElementById("console-tabs");
  const close = document.getElementById("close-console");
  const hint = document.getElementById("console-hint");
  const records = new Map();
  let active,
    owner,
    number = 0,
    reserveSpace = false,
    replay = false;

  function resize() {
    if (
      shelf.hidden ||
      !active ||
      active.pane.hidden ||
      !active.pane.offsetWidth
    )
      return;
    active.fit.fit();
  }
  function layout() {
    shelf.hidden = replay || !(reserveSpace || records.size);
    close.hidden = !records.size;
    hint.hidden = !!records.size;
    if (!records.size) tabs.textContent = "Terminal";
    requestAnimationFrame(resize);
  }
  function select(record) {
    active = record;
    for (const row of records.values()) {
      row.pane.hidden = row !== record;
      row.button.setAttribute("aria-selected", String(record === row));
    }
    layout();
    if (record) record.view.focus();
  }
  function remove(row) {
    if (!row || !records.delete(row.key)) return;
    if (!row.done) window.terminalControl("close", row.key).catch(() => {});
    row.button.remove();
    row.pane.remove();
    row.view.dispose();
    if (row === active) select([...records.values()].at(-1));
    else layout();
  }
  async function read(row) {
    try {
      const part = await window.terminalControl("read", row.key);
      if (!records.has(row.key)) return;
      if (!part) throw Error("Terminal closed");
      if (part.text) row.view.write(part.text);
      if (part.status === null) {
        setTimeout(() => {
          if (records.has(row.key)) read(row);
        }, 100);
        return;
      }
      row.done = true;
      row.button.dataset.result = part.status === 0 ? "done" : "failed";
      row.button.title = "Exit " + part.status + " · Return to close";
    } catch {
      if (!records.has(row.key)) return;
      row.done = true;
      row.button.dataset.result = "failed";
      row.view.writeln("Terminal unavailable.");
    }
  }
  function open({ key, language }) {
    window.shortcutNote?.("");
    if (records.size >= 6)
      remove(
        [...records.values()].find((r) => r.done) ||
          records.values().next().value,
      );
    const pane = document.createElement("div");
    pane.className = "terminal-pane";
    const button = document.createElement("button");
    button.setAttribute("role", "tab");
    button.textContent = language + " " + ++number;
    button.dataset.result = "running";
    const view = new xterm.Terminal({
      fontFamily: '"JetBrains Mono Variable", monospace',
      fontSize: Math.max(12, Math.min(18, Math.round(innerWidth * 0.009))),
      lineHeight: 1.36,
      cursorBlink: false,
      disableStdin: true,
      scrollback: 1000,
      allowProposedApi: false,
      theme: {
        background: "#07141e",
        foreground: "#d9e5ea",
        cursor: "#527d88",
        selectionBackground: "#285160",
      },
    });
    const fit = new xterm.FitAddon();
    view.loadAddon(fit);
    const row = { view, key, fit, pane, button, done: false };
    if (!records.size) tabs.replaceChildren();
    tabs.append(button);
    panes.append(pane);
    records.set(key, row);
    button.onclick = () => select(row);
    shelf.hidden = false;
    view.open(pane);
    select(row);
    read(row);
  }
  close.onclick = () => remove(active);
  shelf.addEventListener(
    "keydown",
    (e) => {
      if (
        e.key === "Enter" &&
        active?.done &&
        e.target.closest(".terminal-pane")
      ) {
        e.preventDefault();
        remove(active);
      }
    },
    true,
  );
  new ResizeObserver(resize).observe(panes);
  document.fonts.ready.then(resize);
  return {
    open,
    reserve(present) {
      reserveSpace = present;
      layout();
    },
    sync(sid, problem, history) {
      const next = sid + "/" + problem;
      if (next !== owner) {
        for (const row of [...records.values()]) remove(row);
        owner = next;
        number = 0;
      }
      if (replay !== history) {
        replay = history;
        layout();
      }
    },
  };
})();
