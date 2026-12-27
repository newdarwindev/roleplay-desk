"use strict";

// Shared by the recording panel and the read-only practice window. This
// renderer has no connection, media, transcript storage or command handlers.
window.panelLayout = (() => {
  // Fit the spoken text first. Scale individual equations independently so one
  // wide fraction doesn't force every sentence down to a tiny font.
  function fit(answer, follow) {
    if (!answer.firstChild || !answer.clientWidth) return;
    if (answer.querySelector(".placeholder")) {
      answer.style.removeProperty("font-size");
      return;
    }
    const math = [
      ...answer.querySelectorAll(".katex-display > .katex, eq > .katex"),
    ];
    const before = answer.scrollTop;
    const layout = (size) => {
      answer.style.fontSize = size + "px";
      for (const el of math) {
        el.style.removeProperty("font-size");
        const container =
          el.closest(".katex-display") || el.closest("li,p") || answer;
        const width = container.clientWidth - 8;
        const actual = Math.max(
          el.scrollWidth,
          el.getBoundingClientRect().width,
        );
        if (actual > width && width > 0)
          el.style.fontSize = width / actual + "em";
      }
      return (
        answer.scrollHeight <= answer.clientHeight + 1 &&
        answer.scrollWidth <= answer.clientWidth + 1
      );
    };
    // At the comfortable reading floor, overflow goes to this pane alone.
    let lo = Math.round(
      Math.max(22, Math.min(42, innerHeight * 0.032, innerWidth * 0.045)),
    );
    let hi = Math.max(
      lo,
      Math.floor(Math.min(innerHeight * 0.16, answer.clientWidth * 0.1)),
    );
    if (layout(lo)) {
      while (lo < hi) {
        const mid = Math.ceil((lo + hi) / 2);
        if (layout(mid)) lo = mid;
        else hi = mid - 1;
      }
      layout(Math.max(22, Math.round(lo * 0.9)));
    }
    if (follow) follow();
    else answer.scrollTop = before;
  }

  function turn(row) {
    const el = document.createElement("div");
    el.className = "turn" + (row.role === "INTERVIEWER" ? " interviewer" : "");
    const time = document.createElement("time");
    time.textContent = new Date(row.at * 1000).toLocaleTimeString("en-GB", {
      hour12: false,
    });
    const who = document.createElement("span");
    who.className = "who";
    who.textContent = row.role;
    const what = document.createElement("span");
    what.className = "said";
    what.textContent = row.text;
    el.append(time, who, what);
    return el;
  }

  function arrange(answer, { pair, track, label = "Say this" } = {}) {
    const content = document.createElement("div");
    content.id = "answer-inner";
    const visual = document.createElement("section");
    visual.id = "visual";
    visual.setAttribute("aria-label", "Reference");
    const lines = document.createElement("div");
    lines.id = "spoken";
    lines.setAttribute("aria-label", label);
    lines.append(...answer.childNodes);
    // Move self-contained examples and display equations above the words. An
    // inline symbol embedded in a sentence still belongs to that sentence.
    for (const node of [
      ...lines.querySelectorAll(".example,table,section:has(eqn),eqn"),
    ]) {
      if (lines.contains(node)) visual.append(node);
    }
    for (const node of [...lines.querySelectorAll("li,p")]) {
      if (node.querySelector("eq")) {
        const prose = node.cloneNode(true);
        prose.querySelectorAll("eq").forEach((el) => el.remove());
        if (!prose.textContent.trim())
          visual.append(...node.querySelectorAll("eq"));
      }
      if (!node.textContent.trim()) node.remove();
    }
    for (const node of lines.querySelectorAll("ul:empty,ol:empty"))
      node.remove();
    pair?.(visual, lines);
    if (visual.childNodes.length) content.append(visual);
    if (lines.textContent.trim()) {
      track?.(content, lines);
      content.append(lines);
    }
    answer.replaceChildren(content);
  }

  return Object.freeze({ fit, turn, arrange });
})();
