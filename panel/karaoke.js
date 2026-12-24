"use strict";
// Read only normal speech text. DOM Ranges leave typography, copying, and
// KaTeX's visual and accessible representations intact.
window.readAlong = (() => {
  const word = /[\p{L}\p{N}]+(?:[’'][\p{L}\p{N}]+)*/gu;
  const numbers = "zero one two three four five six seven eight nine ten".split(
    " ",
  );
  function normalize(raw) {
    const s = raw.toLowerCase().replace(/[’']/g, "");
    return numbers.includes(s) ? String(numbers.indexOf(s)) : s;
  }
  function words(text) {
    return (text.match(word) || []).map(normalize);
  }

  // Look ahead only a few words. A restart, filler or repeated common word
  // must not jump over an entire sentence. Never paint skipped words as heard.
  function align(script, heard) {
    let cursor = 0;
    const matches = [];
    for (let i = 0; i < heard.length && cursor < script.length; i++) {
      for (let j = cursor; j < Math.min(cursor + 7, script.length); j++) {
        if (script[j].key !== heard[i]) continue;
        const pair =
          i + 1 < heard.length && script[j + 1]?.key === heard[i + 1];
        if (j > cursor && !pair && (j - cursor > 2 || heard[i].length < 4))
          continue;
        matches.push(j);
        cursor = j + 1;
        break;
      }
    }
    return { matches, cursor };
  }

  let script = [],
    last = "",
    cursor = null,
    meter,
    stats = {};
  function clear() {
    for (const name of ["spoken", "interim", "up-next"])
      CSS.highlights.delete(name);
    script = [];
    last = "";
    cursor = null;
    stats = { spoken_words: 0, partial_words: 0, total_words: 0 };
    meter = null;
  }
  function attach(el, counter) {
    clear();
    const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) {
      const node = walk.currentNode;
      if (node.parentElement.closest("pre,.katex,eq,eqn,button,table,.tools"))
        continue;
      for (const m of node.data.matchAll(word)) {
        const range = new Range();
        range.setStart(node, m.index);
        range.setEnd(node, m.index + m[0].length);
        script.push({ key: normalize(m[0]), range });
      }
    }
    meter = counter;
    meter.parentElement.hidden = !script.length;
  }
  function update(s) {
    if (!meter || !script.length) return false;
    const final = s.spoken || "";
    const partial = s.partial?.text || "";
    const key = JSON.stringify([final, partial]);
    if (key === last) return false;
    last = key;
    const locked = align(script, words(final));
    const tentative = align(script.slice(locked.cursor), words(partial));
    const marked = tentative.matches.map((index) => index + locked.cursor);
    const i = locked.cursor + tentative.cursor;
    const paint = (name, indices) =>
      CSS.highlights.set(
        name,
        new Highlight(...indices.map((index) => script[index].range)),
      );
    paint("spoken", locked.matches);
    paint("interim", marked);
    paint("up-next", i < script.length ? [i] : []);
    cursor = i ? script[Math.min(script.length - 1, i)].range : null;
    stats = {
      spoken_words: locked.matches.length,
      partial_words: marked.length,
      total_words: script.length,
    };
    meter.textContent =
      locked.matches.length + marked.length + " / " + script.length;
    meter.parentElement.dataset.live = String(marked.length > 0);
    meter.parentElement.title =
      locked.matches.length +
      " matched · " +
      marked.length +
      " provisional · underline marks the next word";
    return true;
  }
  return { clear, attach, update, cursor: () => cursor, stats: () => stats };
})();
