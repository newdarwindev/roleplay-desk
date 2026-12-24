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
    method: action === "status" ? "GET" : "POST",
    headers: { "X-Roleplay": "mic" },
    cache: "no-store",
  });
  if (!res.ok) throw Error("Check unavailable");
  return res.json();
}
function fail() {
  bars.classList.remove("playing");
  ui("speaker").textContent = "CHECK INCOMPLETE";
  show(
    "NOT PASSED",
    "Check with the operator",
    "Verify recording has stopped. A new test is required before an interview.",
  );
}
async function follow(status) {
  button.disabled = true;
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
          "Mic check complete",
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
      show("OFFLINE", "Voice captured", "Ask the operator to reopen the saved result.");
      return;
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
  if (["saving", "captured", "passed"].includes(status.phase)) return follow(status);
  const profile = await (await fetch("profile.json")).json();
  if (status.phase !== "idle") throw Error("Already used");
  ui("state").textContent = "READY";
  button.disabled = false;
  button.onclick = async () => {
    button.disabled = true;
    const audio = new Audio("audio/q2.mp3");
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
