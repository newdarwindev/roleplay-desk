const ui = (id) => document.getElementById(id);
const button = ui("begin"),
  bars = ui("bars");
for (let i = 0; i < 25; i++) {
  const bar = document.createElement("i");
  bar.style.setProperty(
    "--h",
    12 + Math.sin((i * Math.PI) / 24) * (35 + 22 * Math.cos(i * 1.4)) + "px",
  );
  bar.style.setProperty("--d", -i * 0.18 + "s");
  bars.append(bar);
}
function show(state, title, hint) {
  ui("state").textContent = state;
  ui("line").textContent = title;
  ui("hint").textContent = hint;
}
async function api(action) {
  const res = await fetch(action, {
    method: ["status", "excerpt"].includes(action) ? "GET" : "POST",
    headers: { "X-Roleplay": "mic" },
    cache: "no-store",
  });
  if (!res.ok) throw Error("Check unavailable");
  return res.json();
}
function fail(issue) {
  ui("skip-code").hidden = true;
  ui("time-left").hidden = true;
  button.hidden = true;
  ui("cancel").hidden = true;
  bars.classList.remove("playing");
  ui("answer-box").hidden = true;
  ui("solution").value = "";
  ui("highlight").hidden = true;
  ui("given").hidden = true;
  ui("speaker").textContent = "CHECK INCOMPLETE";
  if (issue === "permissions") {
    return show(
      "NOT PASSED",
      "Recording permission needed",
      "Choose Desk → Check permissions. Allow the microphone and screen recording with system audio in macOS, then reopen Desk and start a new check.",
    );
  }
  if (issue === "connection") {
    return show(
      "NOT PASSED",
      "Strix captions unavailable",
      "Wait for Desk to finish saving. Choose Check Strix on the Mac and confirm the Strix display is ready before starting a new check.",
    );
  }
  if (issue === "mic") {
    return show(
      "NOT PASSED",
      "No live microphone signal",
      "Check the Mac's input and microphone permission. Once Desk is idle, reopen it and start a new check.",
    );
  }
  if (issue === "reply") {
    return show(
      "NOT PASSED",
      "Couldn’t confirm the spoken line",
      "The final transcript didn’t match the line. Check the microphone and try again.",
    );
  }
  show(
    "NOT PASSED",
    "Check with the operator",
    "Verify recording has stopped. A new test is required before an interview.",
  );
}
async function follow(status, reloaded = false) {
  button.hidden = true;
  const cancel = ui("cancel");
  cancel.hidden = !reloaded;
  let cancelled = false;
  if (reloaded) {
    ui("speaker").textContent = "PRACTICE ALREADY STARTED";
    show(
      status.phase === "starting" ? "STARTING" : "RECORDING",
      "Recording in progress",
      "Return to the original tab to continue. If it was closed or reloaded, end this take and start a fresh check.",
    );
    cancel.onclick = async () => {
      cancelled = true;
      cancel.disabled = true;
      await api("cancel").catch(() => {});
      fail();
    };
  }
  ui("highlight").hidden = true;
  while (!cancelled) {
    if (status.phase === "failed") return fail(status.issue);
    if (["saving", "captured", "passed"].includes(status.phase))
      cancel.hidden = true;
    if (status.phase === "answer" && Number.isInteger(status.seconds_left)) {
      const label = "RECORDING · " + status.seconds_left + " s";
      if (ui("state").textContent !== label) ui("state").textContent = label;
    }
    if (status.phase === "saving") {
      ui("speaker").textContent = "FINISHING RECORDING";
      show(
        "SAVING",
        "Checking the transcript and video…",
        "No further action needed.",
      );
    }
    if (status.phase === "captured" || status.phase === "passed") {
      ui("speaker").textContent = "RECORDING STOPPED";
      button.hidden = true;
      if (status.phase === "passed") {
        show(
          "PASSED",
          status.mode === "longer"
            ? "Practice delivered"
            : "Mic check complete",
          "The operator verified the recording and delivery.",
        );
        await api("shown").catch(() => {});
        return;
      }
      show(
        "PENDING",
        "Voice captured",
        "Waiting for the operator to verify recording and delivery.",
      );
    }
    await new Promise((resolve) => setTimeout(resolve, 400));
    if (cancelled) return;
    try {
      status = await api("status");
    } catch (error) {
      if (status.phase !== "captured") throw error;
      show(
        "OFFLINE",
        "Voice captured",
        "Ask the operator to reopen the saved result.",
      );
      return;
    }
  }
}
function practiceEditor() {
  const field = ui("solution"),
    feedback = ui("edit-feedback"),
    copy = ui("copy-example"),
    insert = ui("insert-example");
  let turn = -1,
    revision = 0,
    pending = false,
    plan = null,
    prior = "";
  function reset() {
    revision++;
    pending = false;
    plan = null;
    feedback.textContent = "";
  }
  function setTurn(next, previous = "") {
    reset();
    turn = next;
    prior = previous;
    copy.disabled = insert.disabled = next < 0;
  }
  function report(message) {
    feedback.textContent = message;
  }
  function position() {
    return [field.value, field.selectionStart, field.selectionEnd];
  }
  function matches(snapshot) {
    return position().every((v, i) => v === snapshot[i]);
  }
  function replace(text, start, end) {
    if (field.value.length - end + start + text.length > field.maxLength) {
      report("The example won’t fit. Select the text to replace.");
      return false;
    }
    field.setRangeText(text, start, end, "end");
    field.dispatchEvent(new Event("input", { bubbles: true }));
    return true;
  }
  // Plan edits inside this textarea. Only a deliberate code submission sends a draft.
  const tokens = (text) =>
    text.match(/\s*(?:[\p{L}\p{N}_]+|<=|>=|==|!=|:=|\*\*|\/\/|[^\s])|\s+$/gu) ||
    [];
  function step() {
    const { steps, start, end, mode } = plan;
    if (!steps.length)
      return report("Complete. Review the code before continuing.");
    const text = steps.shift();
    if (!replace(text, start, end)) {
      plan = null;
      return;
    }
    plan = {
      steps,
      mode,
      start: start + text.length,
      end: start + text.length,
      snapshot: position(),
    };
    report(
      steps.length
        ? `${steps.length} steps left. Press ${mode === "KeyN" ? "⌃⌥N" : "⌃⌥M"} again.`
        : "Complete. Review the code before continuing.",
    );
  }
  function begin(mode, code) {
    let start = field.selectionStart,
      end = field.selectionEnd;
    if (mode === "KeyV") {
      if (replace(code, start, end))
        report("Example inserted. Review it before continuing.");
      return;
    }
    if (mode === "KeyN" && start !== end)
      return report("Place the cursor where you want to insert a word.");
    if (mode === "KeyM" && start === end) {
      if (!prior || field.value !== prior)
        return report("Select the old code to edit.");
      start = 0;
      end = prior.length;
    }
    const before = tokens(field.value.slice(start, end)),
      after = tokens(code);
    while (before.length && before[0] === after[0]) {
      start += before.shift().length;
      after.shift();
    }
    while (before.length && before.at(-1) === after.at(-1)) {
      end -= before.pop().length;
      after.pop();
    }
    if (!after.length && start === end)
      return report("This selection already matches the example.");
    plan = { mode, start, end, steps: after.length ? after : [""] };
    step();
  }
  async function act(mode) {
    if (
      turn < 0 ||
      pending ||
      field.disabled ||
      field.readOnly ||
      document.activeElement !== field
    )
      return;
    if (plan && mode === plan.mode) {
      if (matches(plan.snapshot)) return step();
      reset();
      return report(
        "Selection changed. Press the shortcut again to start here.",
      );
    }
    reset();
    const id = revision,
      snapshot = position();
    pending = true;
    report("Getting the current example…");
    try {
      const sample = await api("example");
      if (id !== revision) return;
      if (
        turn !== sample.turn ||
        !document.hasFocus() ||
        field !== document.activeElement ||
        field.disabled ||
        field.readOnly ||
        !matches(snapshot)
      )
        return report("Editor changed. Check the selection and try again.");
      if (!sample.code)
        return report(
          "Wait for the current Python example on Strix, then try again.",
        );
      if (mode === "KeyC") {
        await navigator.clipboard.writeText(sample.code);
        if (id === revision) report("Copied. Press ⌘V to paste.");
      } else begin(mode, sample.code);
    } catch {
      if (id === revision)
        report(
          mode === "KeyC"
            ? "Copy unavailable. Use Insert example instead."
            : "Example unavailable. Try again or continue without code.",
        );
    } finally {
      if (id === revision) pending = false;
    }
  }
  field.addEventListener("keydown", (e) => {
    if (
      !e.ctrlKey ||
      !e.altKey ||
      e.metaKey ||
      e.shiftKey ||
      e.isComposing ||
      !["KeyC", "KeyV", "KeyN", "KeyM"].includes(e.code)
    )
      return;
    e.preventDefault();
    if (!e.repeat) act(e.code);
  });
  field.addEventListener("input", reset);
  field.addEventListener("blur", reset);
  for (const [control, mode] of [
    [copy, "KeyC"],
    [insert, "KeyV"],
  ]) {
    control.onclick = () => {
      field.focus();
      act(mode);
    };
  }
  return setTurn;
}

async function longer() {
  document.body.classList.add("longer-practice");
  const { highlight } = await api("excerpt");
  const questions = [
    [
      "vacancy",
      "At Northwind, a database change could break older clients. Write a Python check that all the old fields still exist. How would you test it?",
    ],
    [
      "resume",
      "Now change the check to count missing fields. In the résumé example on screen, what did you own, and how did you measure the result?",
    ],
  ];
  let turn = -1;
  let audio;
  let ended = false;
  let firstSolution = "";
  const solution = ui("solution");
  const skip = ui("skip-code"),
    clock = ui("time-left");
  const setEditor = practiceEditor();
  let timer, monitor;
  function controls(enabled) {
    button.disabled = skip.disabled = !enabled;
    setEditor(enabled ? turn : -1, firstSolution);
  }
  function retire() {
    clearInterval(timer);
    clearTimeout(monitor);
    clock.hidden = skip.hidden = true;
    controls(false);
    firstSolution = "";
  }
  // Recognition can stop between button presses. Retire the editor promptly
  // instead of leaving an apparently live ten-minute countdown.
  async function checkRecording(misses = 0) {
    const status = await api("status").catch(() => null);
    if (ended || turn >= 2) return;
    if (status?.phase === "failed" || (!status && misses >= 2)) {
      ended = true;
      if (audio) audio.pause();
      retire();
      fail(status?.issue);
      return;
    }
    monitor = setTimeout(() => checkRecording(status ? 0 : misses + 1), 600);
  }
  function startClock(seconds) {
    const deadline = Date.now() + seconds * 1000;
    clock.hidden = false;
    const tick = () => {
      const left = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
      clock.textContent =
        Math.floor(left / 60) + ":" + String(left % 60).padStart(2, "0");
      clock.classList.toggle("ending", left <= 60);
      if (!left && !ended && turn < 2) {
        ended = true;
        if (audio) audio.pause();
        retire();
        ui("answer-box").hidden = true;
        solution.value = "";
        ui("hint").textContent =
          "Time’s up. Waiting for the recorder to finish.";
        follow({ phase: "saving", mode: "longer" }).catch(() => fail());
      }
    };
    tick();
    if (!clock.hidden) timer = setInterval(tick, 1000);
  }
  const answerBox = ui("answer-box");
  const given = ui("given");
  const sameCode = (left, right) => {
    const normalize = (value) =>
      value.replace(/#.*$/gm, "").replace(/\s+/g, "").trim();
    return normalize(left) === normalize(right);
  };
  ui("speaker").textContent = "FICTIONAL VACANCY · NORTHWIND PRACTICE LAB";
  show(
    "READY",
    "Backend engineer",
    "Answer both questions aloud in up to 10 minutes. Coding is optional. The recording includes your microphone, screen, résumé excerpt and any code you type.",
  );
  ui("highlight").textContent = highlight;
  ui("highlight").hidden = false;
  given.textContent =
    "Given fields\nold_fields = {'id', 'name'}\nnew_fields = {'id', 'status'}";
  button.textContent = "Start two questions";
  button.disabled = false;
  ui("cancel").onclick = async () => {
    if (ended) return;
    ended = true;
    retire();
    if (audio) audio.pause();
    await api("cancel").catch(() => {});
    fail();
  };
  button.onclick = () => advance(false);
  skip.onclick = () => advance(true);
  async function advance(skipCode) {
    if (ended || button.disabled || (skipCode && (turn < 0 || skip.disabled)))
      return;
    controls(false);
    try {
      if (turn < 0) {
        ui("cancel").hidden = false;
        ui("highlight").hidden = true;
        given.hidden = false;
        ui("speaker").textContent = "PREPARING";
        show(
          "STARTING",
          "Connecting to Strix…",
          "Checking the microphone. Wait for the question.",
        );
        const start = await api("start");
        if (start.phase === "failed") return fail(start.issue);
        if (start.phase !== "listening") throw Error("No capture");
        if (ended) return;
        startClock(start.seconds_left ?? 600);
        if (ended) return;
        monitor = setTimeout(checkRecording, 600);
      } else {
        const entered = skipCode ? "" : solution.value.trim();
        if (!skipCode && !entered) {
          ui("hint").textContent =
            "Enter your Python answer or choose “" + skip.textContent + "”.";
          solution.focus();
          controls(true);
          return;
        }
        if (
          !skipCode &&
          turn === 1 &&
          firstSolution &&
          sameCode(firstSolution, entered)
        ) {
          ui("hint").textContent =
            "Change the code meaningfully to count missing fields before finishing.";
          solution.focus();
          controls(true);
          return;
        }
        ui("hint").textContent = skipCode
          ? "Checking your spoken answer…"
          : "Checking your code and spoken answer…";
        const result = await fetch("advance", {
          method: "POST",
          headers: {
            "X-Roleplay": "mic",
            "Content-Type": "application/json",
          },
          cache: "no-store",
          body: JSON.stringify(
            skipCode ? { turn, skip_code: true } : { turn, solution: entered },
          ),
        }).then(async (response) => {
          if (!response.ok) throw Error("Answer could not be submitted");
          return response.json();
        });
        if (ended) return;
        if (result.phase === "failed") {
          ended = true;
          retire();
          return fail(result.issue);
        }
        if (!result.accepted) {
          ui("hint").textContent =
            result.reason ||
            "The answer was not accepted. Revise it and try again.";
          if (!ended) controls(true);
          return;
        }
        if (turn === 0 && !skipCode) firstSolution = solution.value;
      }
      if (ended) return;
      turn++;
      if (turn === 2) {
        retire();
        answerBox.hidden = true;
        solution.value = "";
        ui("highlight").hidden = true;
        given.hidden = true;
        await follow({ phase: "saving", mode: "longer" });
        return;
      }
      ui("mode").textContent = "QUESTION 0" + (turn + 1) + " / 02";
      ui("speaker").textContent = turn ? "YOUR RÉSUMÉ" : "THE VACANCY";
      ui("highlight").hidden = turn === 0;
      given.hidden = false;
      answerBox.hidden = false;
      ui("answer-help").textContent = turn
        ? "To submit code, assign the number of missing fields to result using set difference."
        : "To submit code, assign the subset check to result. The two sets are provided.";
      show(
        "RECORDING",
        questions[turn][1],
        "Listen first. Answer after the question.",
      );
      button.textContent = turn ? "Finish" : "Next question";
      skip.textContent = turn
        ? "Finish without code"
        : "Next question without code";
      skip.hidden = false;
      audio = new Audio("audio/" + questions[turn][0] + ".mp3");
      bars.classList.add("playing");
      await new Promise((resolve, reject) => {
        audio.onended = resolve;
        audio.onerror = reject;
        audio.play().catch(reject);
      });
      if (ended) return;
      bars.classList.remove("playing");
      ui("speaker").textContent = "YOUR TURN · SPEAK NOW";
      ui("hint").textContent =
        turn === 0
          ? "Explain a passing case and a failing case aloud. What if a field was renamed?"
          : "Explain the count aloud, then describe what you owned and how you measured the result.";
      controls(true);
      if (
        document.hasFocus() &&
        [document.body, button, skip].includes(document.activeElement)
      )
        solution.focus({ preventScroll: true });
    } catch {
      await ui("cancel").onclick();
    }
  }
}
async function init() {
  if (location.protocol !== "http:") {
    show(
      "OFFLINE",
      "Start from Roleplay Desk",
      "Use scripts/desk preflight to connect the recorder.",
    );
    return;
  }
  const status = await api("status");
  if (status.phase === "failed") return fail(status.issue);
  if (status.mode === "longer") {
    document.title = "Two-question practice · Roleplay Desk";
    ui("mode").textContent = "PRACTICE / 02";
    if (status.phase === "idle") return longer();
  }
  if (["saving", "captured", "passed"].includes(status.phase))
    return follow(status);
  if (["starting", "listening", "answer"].includes(status.phase))
    return follow(status, true);
  const profile = await (await fetch("profile.json")).json();
  if (status.phase !== "idle") throw Error("Already used");
  ui("mode").textContent = profile.topic.toUpperCase() + " / " + profile.id;
  ui("state").textContent = "READY";
  button.disabled = false;
  button.onclick = async () => {
    button.disabled = true;
    let audio;
    button.hidden = true;
    try {
      ui("speaker").textContent = "PREPARING";
      show(
        "STARTING",
        "Connecting to Strix…",
        "Checking the microphone. Wait for the question.",
      );
      const start = await api("start");
      if (start.phase === "failed") return fail(start.issue);
      if (start.phase !== "listening") throw Error("No audio");
      audio = new Audio("audio/short/" + profile.id + ".mp3");
      ui("speaker").textContent = "INTERVIEWER";
      show(
        "RECORDING",
        profile.question,
        "Listen first. Your line will appear next.",
      );
      bars.classList.add("playing");
      await new Promise((resolve, reject) => {
        audio.onended = resolve;
        audio.onerror = reject;
        audio.play().catch(reject);
      });
      bars.classList.remove("playing");
      ui("speaker").textContent = "CHECKING THE ANSWER";
      ui("hint").textContent =
        "Waiting for speech recognition and the Strix display…";
      const played = await api("played");
      if (played.phase === "failed") return fail(played.issue);
      if (played.phase !== "answer") throw Error("Answer unavailable");
      ui("speaker").textContent = "YOUR TURN · SPEAK NOW";
      show(
        "RECORDING",
        profile.answer,
        "Say this aloud once. Recording stops automatically.",
      );
      await follow(await api("status"));
    } catch {
      if (audio) audio.pause();
      await api("cancel").catch(() => {});
      fail();
    }
  };
}
init().catch(fail);
