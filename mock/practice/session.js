"use strict";

// Answers, self-checks and pacing live only in the current practice tab.
let session, tick, draft, reading;
const proposal = $("proposal");

function timeLabel(seconds) {
  const whole = Math.ceil(Math.abs(seconds));
  return [Math.floor(whole / 60), whole % 60]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
}

function updateClock() {
  dailyReport.clock();
  const elapsed = ((session.pausedAt ?? Date.now()) - session.started) / 1000;
  const left = session.minutes * 60 - elapsed;
  $("remaining").textContent = (left < 0 ? "Over by " : "") + timeLabel(left);
  $("remaining").classList.toggle("over", left < 0);
  $("pause").textContent =
    session.pausedAt == null ? "Pause timer" : "Resume timer";
}

$("pause").onclick = () => {
  if (session.pausedAt == null) session.pausedAt = Date.now();
  else {
    session.started += Date.now() - session.pausedAt;
    session.pausedAt = null;
  }
  dailyReport.pause(session.pausedAt != null);
  updateClock();
  savePosition();
};

function localVoice() {
  if (!window.SpeechSynthesisUtterance) return;
  return window.speechSynthesis
    ?.getVoices()
    .find((voice) => voice.localService && /^en(-|$)/i.test(voice.lang));
}

function stopReading() {
  const active = reading;
  reading = null;
  $("speak").textContent = "Read aloud";
  if (active) window.speechSynthesis.cancel();
}

function promptKey(prompt) {
  const { entry, index, part } = session;
  return {
    scenarioId: entry.id,
    revision: entry.revision,
    index,
    part,
    prompt: prompt.normalize("NFKC").trim().replace(/\s+/gu, " "),
  };
}

// Confirmation can reveal the active question's existing example once. It never
// creates a turn, marks an answer, or supplies the text of the example.
document.addEventListener("practice:visible-prompt-confirmed", ({ detail }) => {
  if (
    !detail ||
    !session ||
    !visiblePromptPilot.supports({
      scenarioId: session.entry.id,
      revision: session.entry.revision,
      questionCount: session.entry.questions.length,
    }) ||
    $("training").hidden
  )
    return;
  const { entry, index, part } = session;
  if (
    !Number.isInteger(index) ||
    index < 0 ||
    !Number.isInteger(part) ||
    part < 0
  )
    return;
  const round = entry.questions[index];
  if (
    !round ||
    !Array.isArray(round.followUps) ||
    part > round.followUps.length
  )
    return;
  const turn = part ? round.followUps[part - 1] : round;
  if (!turn || typeof turn.prompt !== "string") return;
  const key = promptKey(turn.prompt);
  if (Object.keys(key).some((k) => key[k] !== detail[k])) return;
  if ($("model").hidden) {
    session.revealed = true;
    renderTurn();
  }
});

function readTurn(guided) {
  const voice = localVoice();
  if (!voice) return;
  const prompt = $("prompt").textContent;
  const text = $("model").hidden
    ? prompt
    : (guided ? prompt + "\n\n" : "") + $("answer").textContent;
  const utterance = new SpeechSynthesisUtterance(text);
  if (guided || $("model").hidden) {
    const key = promptKey(prompt);
    utterance.onstart = () => {
      if (reading === utterance) visiblePromptPilot.spoken(key);
    };
  }
  utterance.voice = voice;
  utterance.lang = voice.lang;
  utterance.onend = () => {
    if (reading !== utterance) return;
    reading = null;
    $("speak").textContent = "Read aloud";
    // Narration can hand the turn to the participant. Only a participant
    // action can mark a response or move to a different question.
    if (guided && session?.phase === "study") {
      session.phase = "repeat";
      renderTurn();
    }
  };
  utterance.onerror = () => {
    if (reading !== utterance) return;
    reading = null;
    $("speak").textContent = "Read aloud";
    $("notice").textContent =
      "Local speech is unavailable. Continue at your own pace.";
  };
  reading = utterance;
  $("speak").textContent = "Stop reading";
  try {
    window.speechSynthesis.speak(utterance);
  } catch {
    utterance.onerror();
  }
}

$("speak").onclick = () => (reading ? stopReading() : readTurn(false));
function updateVoice() {
  $("narration-option").hidden = !localVoice();
  $("speak").hidden = !localVoice();
}
window.speechSynthesis?.addEventListener("voiceschanged", updateVoice);
updateVoice();

function beginTurn() {
  dailyReport.turn(session);
  $("notice").textContent = "";
  session.phase = session.rehearsal ? "study" : "respond";
  session.revealed = false;
  renderTurn();
  if (session.narration) readTurn(true);
}

function nextLabel() {
  if (!session.part) return "Ask follow-up";
  if (session.minutes === 60 && session.part === 1)
    return "Ask second follow-up";
  if (session.index + 1 === session.entry.questions.length)
    return "Finish practice";
  return "Next question";
}

function renderRubric(question) {
  const marks = session.marks[session.index];
  const rows = question.rubric.map((point, i) => {
    const label = make("label");
    const input = make("input");
    input.type = "checkbox";
    input.checked = marks[i];
    input.onchange = () => {
      marks[i] = input.checked;
      savePosition();
    };
    label.append(input, point);
    return label;
  });
  $("rubric").replaceChildren(...rows);
}

function renderAnswerOutline(entry, question, index, part) {
  const panel = $("answer-outline");
  const points = $("outline-points");
  points.replaceChildren();
  $("outline-citation").textContent = "";
  const plan = question.edited
    ? null
    : window.PRACTICE_ANSWER_OUTLINES[entry.id]?.[index]?.[part];
  const outline = plan || question.rubric;
  panel.hidden =
    $("model").hidden || !Array.isArray(outline) || !outline.length;
  if (panel.hidden) return;
  $("outline-heading").textContent = plan ? "Answer outline" : "Rubric checkpoints";
  outline.forEach((point) => points.append(make("li", point)));
  $("outline-citation").textContent = plan
    ? "Explain the trade-offs in your own words."
    : "Use these checkpoints to review the answer.";
}

function renderTurn() {
  stopReading();
  const { entry, index, part, minutes, phase, revealed } = session;
  const question = entry.questions[index];
  const current = part ? question.followUps[part - 1] : question;
  const count = entry.questions.length;
  $("position").textContent =
    "Round " +
    (index + 1) +
    " of " +
    count +
    (part ? " · Follow-up " + part : "");
  $("pace").textContent =
    "Round target · " +
    timeLabel(((count - index - 1) * minutes * 60) / count) +
    " left";
  $("progress").max = count;
  $("progress").value = index + 1;
  $("topic").textContent = question.topic;
  $("alternate").hidden = !part || minutes === 60 || phase === "check";
  if ($("prompt").textContent !== current.prompt)
    $("prompt").textContent = current.prompt;
  visiblePromptPilot.sync({
    ...promptKey(current.prompt),
    questionCount: entry.questions.length,
    followUpCount: question.followUps.length,
    promptElement: $("prompt"),
  });
  $("model").hidden = phase !== "study" && !revealed;
  $("answer").textContent = $("model").hidden ? "" : current.answer;
  renderAnswerOutline(entry, question, index, part);
  $("assessment").hidden = phase !== "check";
  $("report-controls").hidden = !dailyReport.enabled() || phase === "check";
  if (phase === "check") renderRubric(question);
  $("context-heading").textContent = "Practice notes";
  $("evidence").textContent =
    "State your assumptions, describe the trade-offs, and explain how you would test the result.";
  $("citations").replaceChildren();
  if (question.sketch && !$("model").hidden) {
    const flow = make("ol", null, "sketch");
    for (const step of question.sketch) flow.append(make("li", step));
    $("citations").append(make("strong", "Example flow"), flow);
  }
  const cues = {
    study:
      "Study this example. When you’re ready, hide it and repeat the answer aloud.",
    repeat: "Your turn. Repeat the answer in your own words.",
    respond: revealed
      ? "Compare the example with your design. Continue when you’re ready."
      : "Your turn. Talk through your design before checking the answer.",
    check:
      "Check your reasoning against the rubric. Continue when you’re ready.",
  };
  $("cue").textContent = cues[phase];
  $("advance").textContent = {
    study: "Repeat from memory",
    repeat: "I’ve repeated it",
    respond: "I’ve answered",
    check: nextLabel(),
  }[phase];
  $("reveal").hidden = phase === "study" || (phase === "respond" && !revealed);
  $("reveal").textContent = revealed
    ? "Hide model answer"
    : "Show model answer";
  $("speak").hidden = !localVoice();
  window.practiceDisplay?.sync();
  savePosition();
}

$("setup").onsubmit = (event) => {
  event.preventDefault();
  visiblePromptPilot.reset();
  practiceBoard.reset();
  const fields = event.currentTarget.elements;
  const started = Date.now();
  dailyReport.start(selected, started);
  session = {
    entry: selected,
    index: 0,
    part: 0,
    started,
    minutes: Number(fields.minutes.value),
    rehearsal: fields.mode.value === "rehearsal",
    narration: fields.narration.checked && !!localVoice(),
    marks: selected.questions.map((q) => q.rubric.map(() => false)),
  };
  showSession(false);
};

function showSession(resuming) {
  $("track").textContent = selected.title;
  $("mode").textContent =
    (session.rehearsal ? "Candidate rehearsal" : "Interviewer") +
    " · Revision " +
    selected.revision;
  view("training");
  updateClock();
  tick = setInterval(updateClock, 1000);
  if (resuming) {
    renderTurn();
    $("notice").textContent =
      "Resumed this round. Reloading clears drawings, unsaved suggestions and report timing.";
  } else beginTurn();
}

$("draw").onclick = () =>
  practiceBoard.open(session.index, $("prompt").textContent);

$("advance").onclick = () => {
  if (session.phase !== "check") {
    dailyReport.advance(session.phase !== "study");
    session.phase = session.phase === "study" ? "repeat" : "check";
    session.revealed = false;
    renderTurn();
  } else {
    if (session.part === 0 || (session.minutes === 60 && session.part === 1)) {
      session.part++;
    } else if (session.index + 1 === session.entry.questions.length) {
      if (draft || practiceBoard.hasWork()) {
        confirmEnd(true);
        return;
      }
      return finish(true);
    } else {
      session.index++;
      session.part = 0;
    }
    beginTurn();
  }
  $("prompt").focus({ preventScroll: true });
  $("prompt").scrollIntoView({ block: "nearest" });
};

$("alternate").onclick = () => {
  session.part = session.part === 1 ? 2 : 1;
  beginTurn();
};

$("reveal").onclick = () => {
  session.revealed = !session.revealed;
  renderTurn();
};

function toggleDraft(show) {
  proposal.hidden = !show;
  $("suggest").setAttribute("aria-expanded", show);
  $("suggest").textContent = show
    ? "Hide suggestion"
    : draft
      ? "Resume suggestion"
      : "Suggest new scenario";
}

function clearDraft() {
  proposal.reset();
  draft = null;
  toggleDraft(false);
}

$("suggest").onclick = () => {
  $("notice").textContent = "";
  if (!draft) {
    const { entry, index, part } = session;
    draft = { id: entry.id, revision: entry.revision, index, part };
    $("captured").textContent =
      "Attached question · " + $("prompt").textContent;
    proposal.elements.topic.value = entry.questions[index].topic;
  }
  toggleDraft(proposal.hidden);
  if (!proposal.hidden) proposal.elements.request.focus();
};
$("discard").onclick = clearDraft;

proposal.onsubmit = async (event) => {
  event.preventDefault();
  const button = proposal.querySelector(".primary");
  const saved = draft;
  button.disabled = true;
  try {
    const data = Object.fromEntries(new FormData(proposal));
    await request("suggest", { ...saved, ...data });
    $("pending").textContent = ++catalog.pending;
    if (draft !== saved) return;
    clearDraft();
    $("notice").textContent = "Suggestion saved for local review.";
    $("suggest").focus({ preventScroll: true });
    $("prompt").scrollIntoView({ block: "nearest" });
  } catch (error) {
    report(error);
  } finally {
    button.disabled = false;
  }
};

function finish(completed) {
  stopReading();
  visiblePromptPilot.reset();
  practiceBoard.reset();
  clearInterval(tick);
  clearDraft();
  view("complete");
  const { entry, marks, index } = session;
  $("finished").textContent = completed ? "Practice complete" : "Session ended";
  $("finished-title").textContent =
    entry.title + " · Revision " + entry.revision;
  const points = marks.flat().filter(Boolean).length;
  const total = marks.slice(0, index + 1).flat().length;
  $("totals").textContent =
    points +
    " of " +
    total +
    " self-checks marked across the rounds you opened.";
  $("recap").replaceChildren(make("h2", "Review your reasoning"));
  entry.questions.slice(0, index + 1).forEach((q, i) => {
    const row = make("details");
    row.append(
      make(
        "summary",
        q.topic +
          " · " +
          marks[i].filter(Boolean).length +
          " / " +
          q.rubric.length,
      ),
    );
    q.rubric.forEach((point, j) =>
      row.append(make("p", (marks[i][j] ? "✓ " : "○ ") + point)),
    );
    $("recap").append(row);
  });
  dailyReport.finish(entry);
  session = null;
  savePosition();
}

function confirmEnd(completed) {
  dailyReport.stop();
  session.completed = completed;
  $("end").showModal();
}

$("leave").onclick = () => confirmEnd(false);
$("end").onclose = () => {
  if ($("end").returnValue === "end") finish(session.completed);
  $("end").returnValue = "";
};

// Only position, timing and checkmarks survive a same-tab refresh. No
// questions, answers, source text, drafts or drawings go into web storage.
const progressKey = "practice-position";
function savePosition() {
  try {
    if (!session) return sessionStorage.removeItem(progressKey);
    const {
      entry,
      index,
      part,
      phase,
      revealed,
      started,
      pausedAt,
      minutes,
      rehearsal,
      narration,
      marks,
    } = session;
    sessionStorage.setItem(
      progressKey,
      JSON.stringify({
        id: entry.id,
        revision: entry.revision,
        index,
        part,
        phase,
        revealed: phase === "respond" ? false : revealed,
        started,
        pausedAt,
        minutes,
        rehearsal,
        narration,
        marks,
      }),
    );
  } catch {
    // The practice tab also works with browser storage disabled.
  }
}

function validPosition(p, entry) {
  return (
    p.id === entry.id &&
    p.revision === entry.revision &&
    Number.isInteger(p.index) &&
    p.index >= 0 &&
    p.index < entry.questions.length &&
    [0, 1, 2].includes(p.part) &&
    [30, 45, 60].includes(p.minutes) &&
    Number.isSafeInteger(p.started) &&
    p.started > 0 &&
    p.started <= Date.now() &&
    (p.pausedAt == null ||
      (Number.isSafeInteger(p.pausedAt) &&
        p.started <= p.pausedAt &&
        p.pausedAt <= Date.now())) &&
    [p.rehearsal, p.revealed, p.narration].every(
      (v) => typeof v === "boolean",
    ) &&
    (p.rehearsal
      ? ["study", "repeat", "check"]
      : ["respond", "check"]
    ).includes(p.phase) &&
    !(p.phase === "respond" && p.revealed) &&
    Array.isArray(p.marks) &&
    p.marks.length === entry.questions.length &&
    p.marks.every(
      (row, i) =>
        Array.isArray(row) &&
        row.length === entry.questions[i].rubric.length &&
        row.every((v) => typeof v === "boolean"),
    )
  );
}

async function openLibrary() {
  let saved;
  try {
    saved = JSON.parse(sessionStorage.getItem(progressKey));
  } catch {
    // An invalid or unavailable checkpoint starts at the library.
  }
  await library(saved?.id);
  if (!saved) return;
  if (
    selected.id === saved.id &&
    Number.isInteger(saved.revision) &&
    saved.revision > 0 &&
    saved.revision < selected.revision
  )
    await choose(selected, saved.revision);
  if (!validPosition(saved, selected)) return savePosition();
  const fields = $("setup").elements;
  fields.mode.value = saved.rehearsal ? "rehearsal" : "interviewer";
  fields.minutes.value = String(saved.minutes);
  fields.narration.checked = saved.narration;
  session = { ...saved, entry: selected };
  showSession(true);
}

window.addEventListener("beforeunload", (event) => {
  if (
    dailyReport.enabled() ||
    practiceBoard.hasWork() ||
    (draft &&
      (proposal.elements.request.value || proposal.elements.rationale.value))
  ) {
    event.preventDefault();
    event.returnValue = true;
  }
});
openLibrary().catch(report);
