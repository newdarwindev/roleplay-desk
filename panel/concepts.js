"use strict";
// The optional JSON after a fence language references literal code ranges.
// Nothing in this metadata can supply markup, run commands or change the source.
window.concepts = (() => {
  const palette = ["#79D8F7", "#F6C487", "#C5ACFF", "#96E4B1"];
  const colors = palette.map((hex) => {
    const node = document.createElement("span");
    node.style.color = hex;
    return node.style.color;
  });
  function anchors(info) {
    try {
      const parsed = JSON.parse(info.trim().replace(/^\S+\s+/, ""));
      if (
        Array.isArray(parsed) &&
        parsed.length <= 4 &&
        parsed.every((x) => typeof x === "string" && x.length <= 180)
      )
        return parsed;
    } catch {
      /* A plain fence or incomplete streamed tag has no ranges. */
    }
    return [];
  }
  function decorate(node, index, term) {
    node.dataset.concept = String(index);
    node.style.setProperty("--tone", palette[index]);
    node.title = term;
  }
  function markLiteral(code, needle, index, term) {
    if (!needle) return;
    const start = code.textContent.indexOf(needle);
    if (start === -1) return;
    const end = start + needle.length;
    const walk = document.createTreeWalker(code, NodeFilter.SHOW_TEXT);
    const range = new Range();
    let offset = 0;
    while (walk.nextNode()) {
      const node = walk.currentNode;
      const after = offset + node.length;
      if (after > start && offset < end && node.parentElement.closest("mark"))
        return;
      if (start >= offset && start < after)
        range.setStart(node, start - offset);
      if (end > offset && end <= after) {
        range.setEnd(node, end - offset);
        const box = document.createElement("mark");
        decorate(box, index, term);
        box.append(range.extractContents());
        range.insertNode(box);
        return;
      }
      offset = after;
    }
  }
  function pair(visual, lines, samples) {
    const labels = [];
    for (const el of lines.querySelectorAll("strong")) {
      const key = el.textContent.trim().toLowerCase();
      if (!labels.includes(key)) labels.push(key);
      const i = labels.indexOf(key);
      if (palette[i]) el.style.color = palette[i];
    }
    if (!visual.querySelector(".example") || !visual.querySelector(".katex"))
      return;
    const linked = new Set();
    // KaTeX splits a single colored term into adjacent glyph spans. Give the
    // group one background while preserving its math fonts and MathML.
    for (const base of visual.querySelectorAll(".katex-html .katex-base")) {
      let box = null;
      for (const child of [...base.children]) {
        const index = colors.indexOf(child.style.color);
        if (index < 0) {
          box = null;
          continue;
        }
        linked.add(index);
        if (!box || box.dataset.concept !== String(index)) {
          box = document.createElement("span");
          decorate(box, index, labels[index] || "");
          child.before(box);
        }
        box.append(child);
      }
    }
    for (const block of visual.querySelectorAll(".example")) {
      const code = block.querySelector("code");
      const sample = samples[Number(block.dataset.example)];
      if (!code || !sample) continue;
      sample.anchors.forEach((needle, index) => {
        if (linked.has(index))
          markLiteral(code, needle, index, labels[index] || "");
      });
    }
  }
  return { pair, anchors };
})();
