"use strict";

const $ = (id) => document.getElementById(id);
const key = location.hash.slice(1);
const actions = {
  interviewer: ["Interviewer", "Time interviewer", "Stop interviewer"],
  candidate: ["My answer", "Time my answer", "Stop my answer"],
  pause: ["Pause", "Pause", "Resume"],
};
const decisions = new Map(
  [...$("choice").options].map((item) => [item.value, item.text]),
);
let bank, session, current, running, started, stopped, preview;
const seconds = () => (Date.now() - started) / 1000;

function element(tag, text = "") {
  const item = document.createElement(tag);
  item.textContent = text;
  return item;
}

async function post(path, data) {
  const response = await fetch("/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Practice-Key": key },
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(
      body?.error || "Reopen the private practice link from Desk.",
    );
  }
  return response;
}

function showError(error) {
  $("error").textContent = error.message;
  $("error").hidden = false;
  $("error").scrollIntoView({ block: "center" });
}

function stage(view, step, title) {
  for (const id of ["pick", "exercise", "review", "result"])
    $(id).hidden = id !== view;
  $("error").hidden = true;
  $("clock").hidden = !session || view === "result";
  $("step").textContent = step;
  $("heading").textContent = title;
  $("heading").focus();
  window.scrollTo(0, 0);
}

function pick() {
  const used = new Set(session?.turns.map((t) => t.id));
  $("bank").replaceChildren();
  for (const item of bank.values()) {
    if (!used.has(item.id))
      $("bank").add(new Option(item.id + " · " + item.question, item.id));
  }
  $("early").hidden = !session;
  $("start").textContent = session ? "Start next question" : "Start practice";
  stage("pick", "Question bank", session ? "Next question" : "Daily practice");
}

function timeLabel(value) {
  const total = Math.floor(value);
  return [Math.floor(total / 60), total % 60]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
}

function clock() {
  if (!session) return;
  $("elapsed").textContent = timeLabel(stopped ?? seconds());
  $("span").textContent = timeLabel(running ? seconds() - running.at : 0);
}
setInterval(clock, 250);

function mark(kind) {
  const at = seconds();
  if (running && running.at < at) {
    session.intervals.push([running.kind, running.at, at]);
    if (running.kind === "candidate") current.answered_at ??= running.at;
  }
  running = kind && running?.kind !== kind ? { kind, at } : null;
  for (const [name, labels] of Object.entries(actions)) {
    const active = name === running?.kind;
    $(name).setAttribute("aria-pressed", active);
    $(name).textContent = labels[active ? 2 : 1];
    $(name).disabled = running?.kind === "pause" && !active;
  }
  $("speaker").textContent = running
    ? actions[running.kind][0]
    : "Timer stopped";
  clock();
}

for (const name of Object.keys(actions)) $(name).onclick = () => mark(name);

$("start").onclick = () => {
  if (!session) {
    started = Date.now();
    stopped = null;
    session = {
      session_id: "practice-" + crypto.randomUUID().replaceAll("-", ""),
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      started_at: new Date(started).toISOString(),
      intervals: [],
      turns: [],
    };
  }
  const item = bank.get($("bank").value);
  current = { id: item.id, at: seconds(), answered_at: null, change: null };
  $("topic").textContent = item.id + " · " + item.topic;
  $("question").textContent = item.question;
  $("answer").textContent = item.answer;
  $("next").hidden = session.turns.length + 1 === bank.size;
  stage("exercise", "Manual timing", "Question " + (session.turns.length + 1));
  resume();
};

function resume() {
  $("decide").reset();
  $("reasonLabel").hidden = $("decide").hidden = true;
  $("controls").hidden = false;
  current.change = null;
  mark(null);
  $("interviewer").focus();
}
$("resume").onclick = resume;
$("done").onclick = () => {
  mark(null);
  $("controls").hidden = true;
  $("decide").hidden = false;
  $("choice").focus();
};
$("choice").onchange = () => {
  const kind = $("choice").value;
  current.change =
    kind && !["keep", "discard"].includes(kind)
      ? { kind, at: seconds() }
      : null;
  $("reason").disabled = $("reasonLabel").hidden = !current.change;
  $("reason").required = !!current.change;
  $("reason").value = "";
  $("reason").setCustomValidity("");
};
$("reason").oninput = () => $("reason").setCustomValidity("");
$("decide").onsubmit = (event) => {
  event.preventDefault();
  if (current.change) {
    current.change.reason = $("reason").value.trim();
    if (!current.change.reason) {
      $("reason").setCustomValidity("Enter a reason for this request.");
      $("reason").reportValidity();
      return;
    }
  }
  const choice = $("choice").value;
  current.disposition = ["scrap", "discard"].includes(choice)
    ? "scrap"
    : current.change
      ? "revise"
      : "keep";
  session.turns.push(current);
  current = null;
  if (event.submitter === $("next")) pick();
  else review();
};

function invalidate() {
  $("confirm").checked = false;
  $("save").disabled = true;
}

function addInterval([kind, start, end]) {
  const row = element("div");
  row.className = "interval";
  const role = element("select");
  for (const [name, labels] of Object.entries(actions))
    role.add(new Option(labels[0], name));
  role.value = kind;
  const label = element("label", "Activity");
  label.append(role);
  row.append(label);
  for (const [name, value] of [
    ["Start (s)", start],
    ["End (s)", end],
  ]) {
    const input = element("input");
    Object.assign(input, {
      type: "number",
      min: 0,
      step: 0.001,
      max: stopped,
      required: true,
      value,
    });
    const caption = element("label", name);
    caption.append(input);
    row.append(caption);
  }
  const remove = element("button", "Remove");
  remove.type = "button";
  remove.onclick = () => {
    row.remove();
    invalidate();
  };
  row.append(remove);
  $("intervals").append(row);
  invalidate();
}
$("add").onclick = () => addInterval(["candidate", "", ""]);

function showTurn(turn) {
  const item = bank.get(turn.id);
  const section = element("article");
  section.className = "turn";
  const choice =
    turn.change?.kind || (turn.disposition === "scrap" ? "discard" : "keep");
  const decision = element("p", item.id + " · " + decisions.get(choice));
  decision.className = "eyebrow";
  section.append(decision, element("strong", item.question));
  if (turn.change) section.append(element("p", turn.change.reason));
  if (turn.disposition === "scrap" || turn.answered_at === null) {
    section.append(
      element(
        "p",
        turn.disposition === "scrap"
          ? "Excluded from word scores."
          : "No answer timed.",
      ),
    );
  } else {
    section.append(element("p", "Reference · " + item.answer));
    const label = element("label", "Optional transcript for " + item.id);
    const text = element("textarea");
    text.maxLength = 1000;
    text.spellcheck = false;
    const check = element("label");
    check.className = "check";
    const verified = element("input");
    verified.type = "checkbox";
    text.oninput = () => {
      verified.checked = false;
      verified.required = Boolean(text.value.trim());
      check.hidden = !verified.required;
    };
    check.hidden = true;
    label.append(text);
    check.append(
      verified,
      "I verified the reference and the accuracy of this transcript.",
    );
    section.append(label, check);
  }
  $("turns").append(section);
}

function review() {
  // Exclude the review itself. Keep the last explicit action inside [start, stop).
  const last = session.turns.at(-1);
  const lastAction = last.change?.at ?? last.answered_at ?? last.at;
  const end = Math.max(Date.now(), started + Math.round(1000 * lastAction) + 1);
  stopped = (end - started) / 1000;
  session.stopped_at = new Date(end).toISOString();
  $("duration").textContent =
    "Seconds from the start of practice · " +
    stopped +
    " seconds elapsed · " +
    session.timezone;
  $("intervals").replaceChildren();
  $("turns").replaceChildren();
  for (const interval of session.intervals) addInterval(interval);
  for (const turn of session.turns) showTurn(turn);
  invalidate();
  clock();
  stage("review", "Final check", "Review session");
}
$("early").onclick = review;
$("review").oninput = (event) => {
  if (event.target === $("confirm")) $("save").disabled = !event.target.checked;
  else invalidate();
};

function payload() {
  const intervals = [...$("intervals").children].map((row) => {
    const [start, end] = row.querySelectorAll("input");
    if (start.valueAsNumber >= end.valueAsNumber)
      throw new Error("Each interval must end after it starts.");
    return [
      row.querySelector("select").value,
      start.valueAsNumber,
      end.valueAsNumber,
    ];
  });
  const turns = session.turns.map((turn, i) => {
    const row = $("turns").children[i];
    const transcript = row.querySelector("textarea")?.value.trim();
    if (!transcript || !row.querySelector("input").checked) return turn;
    return { ...turn, transcript, verified: true };
  });
  return {
    ...session,
    intervals,
    turns,
    timing_reviewed: $("confirm").checked,
  };
}

$("review").onsubmit = async (event) => {
  event.preventDefault();
  $("error").hidden = true;
  try {
    const data = payload();
    $("editor").disabled = true;
    $("save").textContent = "Creating daily PDF…";
    const response = await post("report", data);
    const pdf = await response.blob();
    if (pdf.type !== "application/pdf")
      throw new Error("Daily PDF unavailable.");
    preview = URL.createObjectURL(pdf);
    $("open").href = preview;
    $("file").textContent = response.headers
      .get("Content-Disposition")
      .split('"')[1];
    $("turns").replaceChildren();
    $("intervals").replaceChildren();
    $("decide").reset();
    session = null;
    stage("result", "Local history", "Practice complete");
  } catch (error) {
    showError(error);
  } finally {
    $("editor").disabled = false;
    $("save").textContent = "Save and create daily PDF";
  }
};
$("restart").onclick = () => {
  URL.revokeObjectURL(preview);
  $("open").removeAttribute("href");
  pick();
};

post("bank", {})
  .then((response) => response.json())
  .then((items) => {
    bank = new Map(items.map((item) => [item.id, item]));
    pick();
  })
  .catch(showError);
