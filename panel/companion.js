"use strict";
// Only loopback views use this bridge. Strix uses Playwright from disk.
(() => {
  if (location.hostname !== "127.0.0.1" || location.protocol !== "http:")
    return;
  const token = location.hash.slice(1);
  history.replaceState(null, "", "/");
  document.body.classList.add("companion");
  document.title = "Roleplay Desk · Mac";
  let current,
    stopped = false,
    misses = 0;
  function idle(label) {
    current = undefined;
    window.renderDesk({
      session: "",
      question_at: "",
      status: "Standing by",
      response: {},
      recent: [],
      companion: true,
      examples: [],
    });
    const box = answer.querySelector(".placeholder");
    if (box)
      box.replaceChildren(glyph("Monitor"), document.createTextNode(label));
  }
  async function request(action, args = {}) {
    const response = await fetch("/" + action, {
      method: "POST",
      cache: "no-store",
      credentials: "omit",
      headers: { "X-Desk-View": token, "Content-Type": "application/json" },
      body: JSON.stringify(args),
      signal: AbortSignal.timeout(5500),
    });
    if (response.status === 410) stopped = true;
    if (!response.ok) throw Error("View unavailable");
    return response.json();
  }
  function sample(index, version) {
    if (!current || version !== current.session + "@" + current.question_at)
      throw Error("Changed question");
    const entry = current.examples?.[index];
    if (
      !current.revision ||
      !entry ||
      entry.code !== samples[index]?.code ||
      entry.language !== samples[index]?.language
    )
      throw Error("Waiting for Strix");
    return { revision: current.revision, index };
  }
  window.exampleAction = (action, index, version) =>
    request(action, sample(index, version));
  window.selectCompanion = async (index) => {
    try {
      await request("select", sample(index, lastQuestion));
    } catch {}
  };
  window.resetProblem = (session, number) =>
    request("reset", { session, number });
  async function update() {
    try {
      if (!token) {
        stopped = true;
        throw Error("Open a new view");
      }
      const next = await request("view");
      current = next;
      misses = 0;
      window.showKeys(next.keys);
      window.renderDesk(next);
    } catch {
      if (++misses >= 2 || stopped) {
        idle(
          stopped
            ? "View ended · reopen from the Desk menu"
            : "Reconnecting to the Mac…",
        );
      }
    }
    if (!stopped)
      setTimeout(update, document.hidden ? 1600 : current?.session ? 300 : 700);
  }
  window.addEventListener("pagehide", () => {
    stopped = true;
    idle("View closed");
  });
  idle("Connecting to the Mac…");
  update();
})();
