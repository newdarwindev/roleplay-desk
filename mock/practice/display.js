"use strict";

(() => {
  const id = location.hash.slice(1);
  history.replaceState(null, "", location.pathname);
  if (!/^[0-9a-f-]{36}$/.test(id) || !window.BroadcastChannel) return;
  const channel = new BroadcastChannel("practice-panel-" + id);
  const $ = (name) => document.getElementById(name);
  const answer = $("answer");
  let check,
    misses = 0;
  let questionKey, shownAnswer;

  function fit() {
    panelLayout.fit(answer);
  }
  new ResizeObserver(fit).observe(answer);

  function clear() {
    clearInterval(check);
    check = null;
    channel.close();
    $("display-title").textContent = "Roleplay Desk";
    $("position").textContent = "Offline practice";
    $("topic").textContent = "";
    $("history").replaceChildren();
    $("phase").textContent = "Window disconnected";
    const message = document.createElement("p");
    message.className = "placeholder";
    message.textContent = "Reopen the answer window from a practice session.";
    answer.replaceChildren(message);
    fit();
  }
  function show(turn) {
    const changed = questionKey !== turn.key;
    if (changed) {
      questionKey = turn.key;
      $("display-title").textContent = turn.title;
      $("topic").textContent = turn.topic;
      $("position").textContent = turn.position;
      $("history").replaceChildren(
        panelLayout.turn({
          role: "INTERVIEWER",
          text: turn.question,
          at: Date.now() / 1000,
        }),
      );
    }
    if (!changed && shownAnswer === turn.answer && shownAnswer) return;
    shownAnswer = turn.answer;
    $("phase").textContent = turn.answer ? "Model answer" : "Your turn";
    const text = document.createElement("p");
    text.textContent = turn.answer || turn.cue;
    answer.replaceChildren(text);
    if (turn.answer) {
      panelLayout.arrange(answer, { label: "Model answer" });
    } else {
      text.className = "placeholder";
    }
    answer.scrollTop = 0;
    fit();
  }

  channel.onmessage = ({ data }) => {
    if (data?.type === "end") {
      clear();
      window.close();
    } else if (data?.type === "turn" || data?.type === "active") {
      misses = 0;
      if (data.type === "turn") show(data);
    }
  };
  channel.postMessage("ready");
  check = setInterval(() => {
    if (++misses > 3) {
      channel.postMessage("close");
      clear();
    } else channel.postMessage("check");
  }, 3500);
  window.addEventListener("pagehide", () => {
    if (check) {
      channel.postMessage("close");
      clear();
    }
  });
})();
