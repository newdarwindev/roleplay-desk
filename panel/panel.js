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
  const index = samples.push({ language, code: raw }) - 1;
  const execute = runners.has(language)
    ? '<button data-action="run" title="Run this example in an isolated terminal on Term">Execute</button>'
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
function follow() {
  auto = true;
  answer.scrollTop = answer.scrollHeight;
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
    Math.max(22, Math.min(42, innerHeight * 0.036, innerWidth * 0.045)),
  );
  let hi = Math.max(
    lo,
    Math.floor(Math.min(innerHeight * 0.26, innerWidth * 0.115)),
  );
  if (layout(lo)) {
    while (lo < hi) {
      const mid = Math.ceil((lo + hi) / 2);
      if (layout(mid)) lo = mid;
      else hi = mid - 1;
    }
    layout(lo);
  }
  if (auto) follow();
  else answer.scrollTop = before;
}
answer.addEventListener("scroll", () => {
  auto = bottom();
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
    if (action === "run" && document.body.dataset.state !== "ready")
      throw Error("Wait for completion");
    const result = await window.exampleAction(action, index, lastQuestion);
    button.textContent = result;
  } catch {
    button.textContent = "Unavailable";
  }
  setTimeout(() => {
    button.disabled = false;
    button.innerHTML = initial;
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
  const mock = bank || s.profile?.mode === "short";
  const live = s.status.startsWith("Listening");
  const age = Math.max(
    0,
    Math.floor(Date.now() / 1000 - Number(s.question_at || Date.now() / 1000)),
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

function refresh() {
  if (!latest) return;
  const s = window.selectDesk(latest);
  const [state, label, empty] = status(s);
  document.body.dataset.state = state;
  at("phase").textContent = label;
  const rows = s.recent.slice(innerWidth <= 640 ? -1 : -2);
  const key = JSON.stringify(rows);
  if (key !== transcript) {
    transcript = key;
    at("history").replaceChildren(...rows.map(turn));
  }
  const question = s.session + "@" + s.question_at;
  const content = s.response?.text || "";
  const signature = JSON.stringify([question, content, empty, state]);
  if (signature === lastReply) return;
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
  } else {
    const message = document.createElement("p");
    message.className = "placeholder";
    message.textContent = empty;
    answer.replaceChildren(message);
  }
  for (const btn of answer.querySelectorAll("button[data-action]"))
    btn.prepend(glyph(btn.dataset.action === "run" ? "Play" : "Copy"));
  if (state !== "ready") {
    for (const b of answer.querySelectorAll("button[data-action]")) {
      b.disabled = true;
      b.title = "Wait for the complete example";
    }
  }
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
    detail: answer.querySelector(".katex")
      ? "math"
      : answer.querySelector(".example code.hljs")
        ? "code"
        : "text",
    samples: document.body.dataset.state === "ready" ? samples : [],
  };
};
window.setInterval(refresh, 500);
window.addEventListener("resize", refresh);
