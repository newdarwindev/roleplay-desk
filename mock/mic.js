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
  button.hidden = true;
  ui("cancel").hidden = true;
  bars.classList.remove("playing");
  ui("answer-box").hidden = true;
  ui("solution").value = "";
  ui("highlight").hidden = true;
  ui("given").hidden = true;
  ui("speaker").textContent = "CHECK INCOMPLETE";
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
async function follow(status) {
  button.hidden = true;
  ui("cancel").hidden = true;
  ui("highlight").hidden = true;
  while (true) {
    if (status.phase === "failed") return fail(status.issue);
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
    "Write each answer in the editor. The recording will show this résumé excerpt and your typed code.",
  );
  ui("highlight").textContent = highlight;
  ui("highlight").hidden = false;
  given.textContent =
    "Given fields\nold_fields = {'id', 'name'}\nnew_fields = {'id', 'status'}";
  button.textContent = "Start two questions";
  button.disabled = false;
  ui("cancel").onclick = async () => {
    ended = true;
    if (audio) audio.pause();
    await api("cancel").catch(() => {});
    fail();
  };
  button.onclick = async () => {
    button.disabled = true;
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
      } else {
        const entered = solution.value.trim();
        if (!entered) {
          ui("hint").textContent =
            "Enter your Python answer before continuing.";
          solution.focus();
          button.disabled = false;
          return;
        }
        if (turn === 1 && sameCode(firstSolution, entered)) {
          ui("hint").textContent =
            "Change the code meaningfully to count missing fields before finishing.";
          solution.focus();
          button.disabled = false;
          return;
        }
        ui("hint").textContent = "Submitting your typed answer…";
        const result = await fetch("advance", {
          method: "POST",
          headers: {
            "X-Roleplay": "mic",
            "Content-Type": "application/json",
          },
          cache: "no-store",
          body: JSON.stringify({ turn, solution: entered }),
        }).then(async (response) => {
          if (!response.ok) throw Error("Answer could not be submitted");
          return response.json();
        });
        if (result.phase === "failed") throw Error("Ended");
        if (!result.accepted) {
          ui("hint").textContent =
            result.reason ||
            "The answer was not accepted. Revise it and try again.";
          button.disabled = false;
          return;
        }
        if (turn === 0) firstSolution = entered;
      }
      if (ended) return;
      turn++;
      if (turn === 2) {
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
        ? "Keep your first answer in place, then use set difference to count missing fields. Assign the count to result. Explain your résumé example aloud."
        : "Write a Python assignment to result using a subset check. After the question, explain how you would test it aloud.";
      show(
        "RECORDING",
        questions[turn][1],
        "Listen first. Answer after the question.",
      );
      button.textContent = turn ? "Finish" : "Next question";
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
          ? "Explain how you would test the check aloud, then continue."
          : "Describe what you owned and how you measured the result aloud, then continue.";
      button.disabled = false;
    } catch {
      await ui("cancel").onclick();
    }
  };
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
      if ((await api("played")).phase !== "answer")
        throw Error("Answer unavailable");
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
