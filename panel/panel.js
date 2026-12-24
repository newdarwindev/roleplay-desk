"use strict";
const at = (id) => document.getElementById(id);
const answer = at("answer");
const jump = at("jump");
const md = markdownit({ html: false, breaks: true, linkify: false })
  .disable(["image", "link", "autolink", "html_block", "html_inline"])
  .use(texmath, {
    engine: katex,
    delimiters: ["dollars", "brackets"],
    katexOptions: {
      trust: false,
      maxExpand: 500,
      maxSize: 16,
      throwOnError: false,
      strict: "ignore",
    },
  });
const runners = new Set([
  "python",
  "py",
  "python3",
  "js",
  "javascript",
  "bash",
  "sh",
  "shell",
  "sql",
  "c",
  "cpp",
  "c++",
]);
let samples = [];
let lastReply = "";
let lastQuestion = "";
let transcript = "";
let latest = null;
let auto = true;

md.renderer.rules.fence = (tokens, i) => {
  const token = tokens[i];
  const syntax = token.info.trim().split(/\s+/)[0].toLowerCase();
  const raw = token.content;
  const language = syntax === "python3" ? "python" : syntax;
  const rendered = hljs.getLanguage(language)
    ? hljs.highlight(raw, { language, ignoreIllegals: true }).value
    : md.utils.escapeHtml(raw);
  const index =
    samples.push({
      language,
      code: raw,
      anchors: concepts.anchors(token.info),
    }) - 1;
  const execute = runners.has(language)
    ? '<button data-action="run" title="Run this example in the adjacent isolated terminal">Execute</button>'
    : "";
  return (
    '<div class="example" data-example="' +
    index +
    '"><div class="tools"><b>' +
    md.utils.escapeHtml(language || "text") +
    '</b><button data-action="copy">Copy</button>' +
    execute +
    '</div><pre><code class="hljs">' +
    rendered +
    "</code></pre></div>"
  );
};

function bottom() {
  return answer.scrollHeight - answer.scrollTop - answer.clientHeight < 32;
}
let followTop = -1;
function follow() {
  auto = true;
  const range = readAlong.cursor();
  if (!range) {
    answer.scrollTop = answer.scrollHeight;
  } else {
    const offset =
      range.getBoundingClientRect().top - answer.getBoundingClientRect().top;
    if (offset > answer.clientHeight * 0.68 || offset < 0)
      answer.scrollTop += offset - answer.clientHeight * 0.34;
  }
  followTop = answer.scrollTop;
  jump.hidden = true;
}
// Fit the spoken text first. Scale individual equations independently so one
// wide fraction doesn't force every sentence down to a tiny font.
function fit() {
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
      const actual = Math.max(el.scrollWidth, el.getBoundingClientRect().width);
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
  if (auto) follow();
  else answer.scrollTop = before;
}
answer.addEventListener("scroll", () => {
  auto = bottom() || Math.abs(answer.scrollTop - followTop) < 2;
  jump.hidden = auto;
});
jump.onclick = follow;
new ResizeObserver(fit).observe(answer);
document.fonts.ready.then(fit);

answer.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button || !event.isTrusted || button.disabled) return;
  const index = Number(button.closest(".example").dataset.example);
  const initial = button.innerHTML;
  const action = button.dataset.action;
  button.disabled = true;
  try {
    if (action === "run" && !runnable()) throw Error("Wait for completion");
    const result = await window.exampleAction(action, index, lastQuestion);
    if (result?.key) {
      window.exampleTerminal.open(result);
      button.textContent = "Opened";
    } else {
      button.textContent = result;
      if (result === "Copied") window.shortcutNote(result);
    }
  } catch {
    button.textContent = "Unavailable";
  }
  setTimeout(() => {
    button.disabled = !runnable();
    button.innerHTML = initial;
    window.syncShortcuts?.();
  }, 1600);
});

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

function status(s) {
  const reply = s.response || {},
    sound = s.audio || {};
  const ended = s.status === "Session ended";
  const bank = s.session?.startsWith("questions-");
  const mock = bank;
  const live = s.status.startsWith("Listening");
  const age = Math.max(
    0,
    Math.floor(
      Date.now() / 1000 -
        Number(s.question_at?.split("~")[0] || Date.now() / 1000),
    ),
  );
  const stale = live && sound.at && Date.now() / 1000 - sound.at > 5;
  at("link").hidden = !live;
  at("link").dataset.light = stale ? "error" : sound.at ? "flow" : "waiting";

  at("sound").dataset.light = stale
    ? "error"
    : !live && (ended || !s.session)
      ? "quiet"
      : !live || sound.state?.startsWith("Transcribing")
        ? "busy"
        : sound.state === "Listening"
          ? "done"
          : "flow";
  at("backend").textContent = live ? (s.status.split("·")[1] || "").trim() : "";
  const soundText = stale
    ? "Audio interrupted"
    : live
      ? sound.state || "Listening"
      : s.status;
  window.measureDesk(s, s.session && !ended ? soundText : "", stale);
  if (s.replay) return ["archive", "History · " + s.replay, ""];
  if (ended) {
    return bank
      ? ["ended", "Display check ended", "Waiting for the Mac."]
      : ["ended", "Recording stopped", "Recording stopped."];
  }
  if (!s.session) {
    return ["idle", "Standing by", "Waiting for the Mac to start."];
  }
  if (stale) return ["error", "Reconnecting", "Waiting for audio to resume…"];
  if (reply.phase === "retained")
    return ["retained", "Follow-up · previous answer", ""];
  if (reply.phase === "ready")
    return [
      "ready",
      bank
        ? "Display check"
        : reply.origin === "mock"
          ? "Mock answer"
          : "Response ready",
      "",
    ];
  if (reply.phase === "streaming") {
    const delay = Math.floor(Date.now() / 1000 - reply.at);
    return delay > 30
      ? ["waiting", "Waiting for Codex · " + delay + "s", ""]
      : ["streaming", "Streaming from Codex", ""];
  }
  if (reply.phase === "interrupted")
    return ["error", "Response interrupted", "Waiting for the operator…"];
  if (mock && s.question_at)
    return ["waiting", "Loading mock answer", "Preparing the example…"];
  if (s.question_at || reply.phase === "waiting")
    return [
      "waiting",
      "Waiting for Codex · " + age + "s",
      "Waiting for the first line…",
    ];
  if (live)
    return [
      "waiting",
      "Ready for question",
      sound.state?.startsWith("Interviewer")
        ? "Listening to the interviewer…"
        : "Waiting for the interviewer…",
    ];
  return ["waiting", "Starting", "Loading speech recognition…"];
}

function runnable() {
  return (
    ["ready", "retained", "ended"].includes(document.body.dataset.state) &&
    ["ready", "retained"].includes(latest?.response?.phase)
  );
}

function arrange(track) {
  const content = document.createElement("div");
  content.id = "answer-inner";
  const visual = document.createElement("section");
  visual.id = "visual";
  visual.setAttribute("aria-label", "Reference");
  const lines = document.createElement("div");
  lines.id = "spoken";
  lines.setAttribute("aria-label", "Say this");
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
  for (const node of lines.querySelectorAll("ul:empty,ol:empty")) node.remove();
  concepts.pair(visual, lines, samples);
  if (visual.childNodes.length) content.append(visual);
  if (lines.textContent.trim()) {
    if (track) {
      const rail = document.createElement("div");
      rail.id = "tracking";
      const count = document.createElement("span");
      rail.append(glyph("Mic"), count);
      content.append(rail);
      readAlong.attach(lines, count);
    }
    content.append(lines);
  }
  answer.replaceChildren(content);
}

function refresh() {
  if (!latest) return;
  const s = window.selectDesk(latest);
  window.exampleTerminal.sync(
    latest.session,
    latest.problem?.number || 1,
    !!s.replay,
  );
  const [state, label, empty] = status(s);
  const problem = s.problem || { number: 1, questions: 0 };
  at("reset-problem").disabled = !problem.can_reset || !!s.replay;
  at("problem-number").textContent =
    "P" + problem.number + " · " + problem.questions;
  at("reset-problem").title =
    (s.companion
      ? "Reset problem context · ⌃⌥P · Problem "
      : "Reset problem context · Ctrl + Alt + P · Problem ") +
    problem.number +
    " · " +
    problem.questions +
    " prompts";
  document.body.dataset.state = state;
  const phase = at("phase");
  const icon = {
    ready: "CircleCheck",
    retained: "History",
    ended: "CircleStop",
    idle: "CirclePause",
    error: "TriangleAlert",
    waiting: "LoaderCircle",
    streaming: "Radio",
    archive: "History",
  }[state];
  if (phase.dataset.icon !== icon) {
    phase.dataset.icon = icon;
    phase.replaceChildren(glyph(icon), document.createElement("span"));
  }
  phase.lastElementChild.textContent = label;
  phase.title = label;
  const rows = s.recent.slice(-6);
  const key = JSON.stringify(rows);
  if (key !== transcript) {
    transcript = key;
    at("history").replaceChildren(...rows.map(turn));
  }
  const question = s.session + "@" + s.question_at;
  const content = s.response?.text || "";
  const signature = JSON.stringify([question, content, empty, state]);
  if (signature === lastReply) {
    window.syncShortcuts?.();
    if (readAlong.update(s) && auto) follow();
    return;
  }
  readAlong.clear();
  if (question !== lastQuestion) auto = true;
  lastQuestion = question;
  lastReply = signature;
  const position = answer.scrollTop;
  samples = [];
  if (content) {
    const html =
      s.replay && s.response.role !== "ANSWER"
        ? "<p>" + md.utils.escapeHtml(content) + "</p>"
        : md.render(content);
    answer.innerHTML = DOMPurify.sanitize(html, {
      ADD_TAGS: ["eq", "eqn"],
      FORBID_TAGS: ["a", "img", "form", "input", "iframe", "style", "script"],
    });
    arrange(!s.replay && (state === "ready" || state === "streaming"));
    readAlong.update(s);
  } else {
    const message = document.createElement("p");
    message.className = "placeholder";
    message.append(glyph(icon), document.createTextNode(empty));
    answer.replaceChildren(message);
  }
  for (const btn of answer.querySelectorAll("button[data-action]"))
    btn.prepend(glyph(btn.dataset.action === "run" ? "Play" : "Copy"));
  if (!runnable()) {
    for (const b of answer.querySelectorAll("button[data-action]")) {
      b.disabled = true;
      b.title = s.replay
        ? "Read-only history"
        : "Wait for the complete example";
    }
  }
  window.installShortcuts?.();
  window.exampleTerminal.reserve(
    !s.companion &&
      !s.replay &&
      samples.some((sample) => runners.has(sample.language)),
  );
  fit();
  if (!auto) answer.scrollTop = position;
  document.fonts.ready.then(fit);
}
window.renderDesk = (s) => {
  latest = s;
  refresh();
  return {
    question: lastQuestion,
    phase: s.response?.phase || "",
    profile: !!s.profile && !at("profile").disabled,
    detail: answer.querySelector(".example code.hljs")
      ? "code"
      : answer.querySelector(".katex")
        ? "math"
        : "text",
    math:
      !!answer.querySelector(".katex") && !answer.querySelector(".katex-error"),
    ...readAlong.stats(),
    samples: runnable() ? samples : [],
  };
};
at("reset-problem").onclick = async (e) => {
  if (!e.isTrusted || e.currentTarget.disabled || !latest?.problem) return;
  const button = e.currentTarget;
  button.disabled = true;
  try {
    const ok = await window.resetProblem(latest.session, latest.problem.number);
    if (!ok) throw Error("Changed");
  } catch {
    button.title = "Problem changed or unavailable";
  }
};
window.setInterval(refresh, 500);
window.addEventListener("resize", refresh);
