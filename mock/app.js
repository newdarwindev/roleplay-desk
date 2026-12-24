const turns = [
  [
    "A release just doubled your service's response time. What would you check first?",
    "How would you make sure that rolling back is safe for customers?",
    "What would you change to catch this problem before the next release?",
  ],
  [
    "I'd compare traces from both versions to find which step got slower.",
    "I'd check database compatibility, then roll back a small share of traffic first.",
    "I'd add a load test and block releases that exceed our latency budget.",
  ],
];
const $ = (id) => document.getElementById(id);
const bars = $("bars");
for (let i = 0; i < 27; i++) {
  const bar = document.createElement("i");
  bar.style.setProperty(
    "--h",
    12 + Math.sin((i * Math.PI) / 26) * (32 + 28 * Math.cos(i * 1.6)) + "px",
  );
  bar.style.setProperty("--d", -i * 0.21 + "s");
  bars.append(bar);
}
let index = 0,
  demo = false,
  player,
  timer,
  phase = "idle";
function cancel() {
  clearTimeout(timer);
  if (player) {
    player.onended = null;
    player.pause();
    player = null;
  }
  bars.classList.remove("playing");
}
function render() {
  const answer = phase === "answer",
    ready = phase === "idle",
    done = phase === "done",
    waiting = phase === "wait";
  const idle = ready || done;
  $("modes").hidden = !idle;
  $("actions").hidden = idle;
  $("next").hidden = !waiting;
  $("next").textContent = index === 2 ? "Finish" : "Next question";
  $("start").textContent = done ? "Practice again" : "Start practice";
  $("replay").textContent = phase === "error" ? "Retry" : "Replay";
  $("count").textContent = idle
    ? "03 QUESTIONS"
    : "QUESTION 0" + (index + 1) + " / 03";
  bars.dataset.role = answer ? "answer" : "question";
  $("speaker").textContent = idle
    ? "ENGINEERING PRACTICE"
    : waiting
      ? "YOUR TURN"
      : answer
        ? "SAMPLE CANDIDATE"
        : "INTERVIEWER";
  $("line").textContent = ready
    ? "Mock interview"
    : done
      ? "Interview complete"
      : phase === "error"
        ? "Audio unavailable"
        : $("subtitles").checked
          ? turns[+answer][index]
          : waiting
            ? "Your turn"
            : answer
              ? "Sample answer"
              : "Listen to the question";
  $("hint").textContent = ready
    ? "Listen to each question and answer out loud."
    : done
      ? "All three questions are complete."
      : phase === "error"
        ? "Check the audio files and try again."
        : waiting
          ? "Answer out loud, then continue when you’re ready."
          : demo
            ? "Playing both roles · Scripted demo"
            : "You can answer when the question ends.";
}
let retryAnswer = false;
function play(answer = false) {
  cancel();
  retryAnswer = answer;
  phase = answer ? "answer" : "question";
  render();
  const audio = new Audio(
    "audio/" + (answer ? "a" : "q") + (index + 1) + ".mp3",
  );
  player = audio;
  audio.onplaying = () => {
    if (audio === player) bars.classList.add("playing");
  };
  audio.onended = () => {
    if (audio !== player) return;
    bars.classList.remove("playing");
    if (demo) {
      timer = setTimeout(() => (answer ? advance() : play(true)), 850);
    } else {
      phase = "wait";
      render();
    }
  };
  audio.play().catch(() => {
    if (audio === player) {
      cancel();
      phase = "error";
      render();
    }
  });
}
function advance() {
  if (index === 2) {
    cancel();
    phase = "done";
    render();
  } else {
    index++;
    play();
  }
}
$("start").onclick = () => {
  demo = false;
  index = 0;
  play();
};
$("demo").onclick = () => {
  demo = true;
  index = 0;
  play();
};
$("reset").onclick = () => {
  cancel();
  phase = "idle";
  render();
};
$("next").onclick = advance;
$("replay").onclick = () => play(retryAnswer);
$("subtitles").onchange = render;
render();
