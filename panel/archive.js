"use strict";
(() => {
  const ui = (id) => document.getElementById(id);
  const dialog = ui("inspector");
  const box = ui("details");
  let current = null,
    replay = null,
    turn = 0;
  function text(tag, value, cls) {
    const el = document.createElement(tag);
    el.textContent = value;
    if (cls) el.className = cls;
    return el;
  }
  function open(title, page, more, fn) {
    ui("inspect-title").textContent = title;
    ui("earlier").disabled = page === 0;
    ui("later").disabled = !more;
    ui("pager").hidden = !page && !more;
    ui("page-label").textContent = "Page " + (page + 1);
    ui("earlier").onclick = () => fn(page - 1);
    ui("later").onclick = () => fn(page + 1);
    if (!dialog.open) dialog.showModal();
  }
  function inspect(page = 0) {
    const profile = (replay || current)?.profile;
    if (!profile) return;
    const { candidate: c, vacancy: v } = profile;
    box.replaceChildren(
      text(
        "small",
        (c.fictional ? "Fictional résumé" : "Résumé") + " · " + c.filename,
      ),
      text("h2", c.name),
      text("div", c.title || "Title not supplied"),
      text("div", c.contacts.join("  ·  ") || "No contacts supplied", "meta"),
      text(
        "small",
        (v.fictional ? "Mock vacancy" : "Vacancy") +
          " · " +
          [v.company, v.title].filter(Boolean).join(" · "),
      ),
      text("div", v.summary),
      text("small", "Experience · " + c.experience.length),
    );
    const size = innerHeight > 780 ? 5 : 2;
    for (const job of c.experience.slice(page * size, (page + 1) * size)) {
      const row = text("div", "", "job");
      row.append(
        text("span", [job.title, job.company].filter(Boolean).join(" · ")),
        text("time", [job.start || "—", job.end || "—"].join(" – ")),
      );
      box.append(row);
    }
    open(
      "Session context",
      page,
      c.experience.length > (page + 1) * size,
      inspect,
    );
  }
  async function browse(page = 0) {
    const data = await window.readArchive("list", page * 6);
    if (!data || ui("past").disabled) return;
    box.replaceChildren();
    if (!data.items.length)
      box.append(text("p", "Completed interviews will appear here."));
    for (const row of data.items) {
      const action = text("button", "", "record");
      action.append(
        text(
          "small",
          new Date(row.started * 1000).toLocaleString("en-GB") +
            " · " +
            row.mode,
        ),
        text("span", row.name + " · " + row.title),
        glyph("ChevronRight"),
      );
      action.onclick = async (e) => {
        if (!e.isTrusted) return;
        const data = await window.readArchive("open", row.session);
        if (!data || ui("past").disabled) return;
        data.turns = data.turns.filter((row) => row.role !== "STATUS");
        if (!data.turns.length) {
          action.lastChild.replaceWith(text("small", "No speech"));
          return;
        }
        replay = data;
        turn = 0;
        dialog.close();
        refresh();
      };
      box.append(action);
    }
    open("Interview history", page, data.more, browse);
  }
  ui("profile").onclick = () => inspect();
  ui("past").onclick = (e) => {
    if (e.isTrusted) browse();
  };
  ui("dismiss").onclick = () => dialog.close();
  ui("prev-turn").onclick = () => {
    if (turn > 0) turn--;
    refresh();
  };
  ui("next-turn").onclick = () => {
    if (replay && turn < replay.turns.length - 1) turn++;
    refresh();
  };
  ui("return-live").onclick = () => {
    replay = null;
    refresh();
  };
  window.selectDesk = (s) => {
    const live = !!s.session && s.status !== "Session ended";
    if (
      current?.session !== s.session ||
      current?.question_at !== s.question_at
    ) {
      if (dialog.open) dialog.close();
      if (ui("gallery").open) ui("gallery").close();
      replay = null;
    }
    current = s;
    if (live) replay = null;
    const profile = (replay || s).profile;
    ui("profile").disabled = !profile;
    ui("profile").lastElementChild.textContent = profile
      ? String(profile.candidate.experience.length)
      : "";
    ui("profile").title = profile
      ? "Résumé and vacancy · " + profile.candidate.experience.length + " roles"
      : "Waiting for résumé and vacancy";
    ui("past").disabled = live;
    ui("past").title = live
      ? "Interview history available after capture"
      : "Interview history";
    ui("review-turn").hidden = !replay;
    if (!replay) return s;
    const row = replay.turns[turn];
    ui("prev-turn").disabled = turn <= 0;
    ui("next-turn").disabled = turn >= replay.turns.length - 1;
    ui("turn-number").textContent = turn + 1 + " / " + replay.turns.length;
    return {
      session: replay.session,
      replay: row.role,
      profile,
      status: "Session ended",
      question_at: "replay-" + turn,
      started: replay.started,
      stopped: replay.ended,
      recent: replay.turns.slice(0, turn + 1).slice(-2),
      response: row,
    };
  };
})();
