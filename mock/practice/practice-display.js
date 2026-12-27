"use strict";

// One short-lived channel for a single second window. The practice server key,
// timing, suggestions, self-checks and unrevealed examples never cross it.
window.practiceDisplay = (() => {
  const open = $("display-open");
  const closeButton = $("display-close");
  if (!window.BroadcastChannel || !crypto.randomUUID) return;
  let channel,
    opening,
    paired = false,
    last = "";

  function close() {
    clearTimeout(opening);
    channel?.postMessage({ type: "end" });
    channel?.close();
    channel = null;
    paired = false;
    last = "";
    closeButton.hidden = true;
    open.hidden = false;
    open.href = "/display.html#" + crypto.randomUUID();
  }

  function sync() {
    if (!channel || !paired || !session || $("training").hidden) return;
    const { entry, index, part, phase } = session;
    const round = entry.questions[index];
    const turn = part ? round.followUps[part - 1] : round;
    const state = {
      type: "turn",
      title: entry.title,
      topic: round.topic,
      position: $("position").textContent,
      key: [entry.id, entry.revision, index, part].join("/"),
      question: turn.prompt,
      answer: phase === "study" || session.revealed ? turn.answer : "",
      cue: $("cue").textContent,
    };
    const signature = JSON.stringify(state);
    if (signature === last) return;
    last = signature;
    channel.postMessage(state);
  }

  open.addEventListener("click", (event) => {
    if (!session || $("training").hidden || channel) {
      event.preventDefault();
      return;
    }
    channel = new BroadcastChannel("practice-panel-" + open.hash.slice(1));
    channel.onmessage = ({ data }) => {
      if (data === "close") {
        close();
      } else if (data === "ready" && !paired) {
        clearTimeout(opening);
        paired = true;
        open.hidden = true;
        closeButton.hidden = false;
        sync();
      } else if (data === "check") {
        channel.postMessage({ type: "active" });
      }
    };
    opening = setTimeout(() => {
      close();
      $("notice").textContent =
        "The answer window did not connect. Allow pop-ups for this practice window and try again.";
    }, 8000);
  });
  closeButton.onclick = close;
  window.addEventListener("pagehide", close);
  close();
  return Object.freeze({ sync, close });
})();
