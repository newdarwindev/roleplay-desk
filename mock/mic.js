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
function fail() {
  button.hidden = true;
  ui("cancel").hidden = true;
  bars.classList.remove("playing");
  ui("speaker").textContent = "CHECK INCOMPLETE";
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
    if (status.phase === "failed") return fail();
    if (status.phase === "saving") {
      ui("speaker").textContent = "MIC RESPONSE RECEIVED";
      show("SAVING", "Checking the video…", "No further action needed.");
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
  const { highlight } = await api("excerpt");
  const questions = [
    [
      "vacancy",
      "At Northwind, you’d own releases. How would you catch a database change that breaks older clients?",
    ],
    [
      "resume",
      "Looking at the example from your résumé on screen, what did you own, and how did you measure the result?",
    ],
  ];
  let turn = -1;
  let audio;
  let ended = false;
  ui("speaker").textContent = "FICTIONAL VACANCY · NORTHWIND PRACTICE LAB";
  show(
    "READY",
    "Backend engineer",
    "You’ll answer two questions about release safety and your experience. The recording will show this résumé excerpt.",
  );
  ui("highlight").textContent = highlight;
  ui("highlight").hidden = false;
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
        ui("speaker").textContent = "PREPARING";
        show("STARTING", "Connecting to Strix…", "Wait for the question.");
        if ((await api("start")).phase !== "listening")
          throw Error("No capture");
      } else {
        ui("hint").textContent =
          "Checking your mic reply and the answer on Strix…";
        const result = await api("advance");
        if (result.phase === "failed") throw Error("Ended");
        if (!result.accepted) {
          ui("hint").textContent =
            "Waiting for both your spoken answer and the operator’s response. Try again when both are visible on Strix.";
          button.disabled = false;
          return;
        }
      }
      if (ended) return;
      turn++;
      if (turn === 2) {
        await follow({ phase: "saving", mode: "longer" });
        return;
      }
      ui("mode").textContent = "QUESTION 0" + (turn + 1) + " / 02";
      ui("speaker").textContent = turn ? "YOUR RÉSUMÉ" : "THE VACANCY";
      ui("highlight").hidden = turn === 0;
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
      ui("hint").textContent = "Answer aloud. Continue when you’ve finished.";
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
    const audio = new Audio("audio/short/" + profile.id + ".mp3");
    try {
      ui("speaker").textContent = "PREPARING";
      show("STARTING", "Connecting to Strix…", "Wait for the question.");
      const start = await api("start");
      if (start.phase !== "listening") throw Error("No audio");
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
      audio.pause();
      await api("cancel").catch(() => {});
      fail();
    }
  };
}
init().catch(fail);
