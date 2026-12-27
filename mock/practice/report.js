"use strict";

// Only explicit timer marks count. A displayed prompt, self-check or example
// answer is never evidence of time spent speaking or of words recognized.
const dailyReport = (() => {
  const form = $("report-review");
  const confirm = $("report-confirm");
  const save = $("report-save");
  const choice = $("report-change");
  const speakers = ["interviewer", "candidate"];
  let data, current, running, started, duration, preview;
  const elapsed = () => (Date.now() - started) / 1000;

  function invalidate() {
    confirm.checked = false;
    save.disabled = true;
  }

  function pdfURL(content) {
    const bytes = Uint8Array.from(atob(content), (c) => c.charCodeAt(0));
    return URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
  }

  function clear() {
    if (preview) URL.revokeObjectURL(preview);
    preview = data = current = running = null;
    $("report-open").removeAttribute("href");
    $("report-result").hidden = form.hidden = true;
    $("report-intervals").replaceChildren();
    $("report-questions").replaceChildren();
    $("report-changes").hidden = true;
    $("report-actions").replaceChildren();
    $("report-reason").value = "";
    form.reset();
    invalidate();
  }

  function start(entry, startTime) {
    clear();
    $("report-request").hidden =
      $("report-option").hidden || !$("report-enable").checked;
    if ($("report-request").hidden) return;
    $("report-enable").checked = false;
    started = startTime;
    data = {
      id: entry.id,
      revision: entry.revision,
      session_id: "library-" + crypto.randomUUID().replaceAll("-", ""),
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      started_at: new Date(started).toISOString(),
      intervals: [],
      turns: [],
    };
    pause(false);
  }

  function clock() {
    if (!data) return;
    $("report-clock").textContent = running
      ? timeLabel(Math.floor(elapsed() - running.at))
      : "Stopped";
  }

  function switchTo(kind) {
    if (!data) return;
    const at = elapsed();
    if (running && running.at < at) {
      data.intervals.push([running.kind, running.at, at]);
      if (running.kind === "candidate") current.answered_at ??= running.at;
    }
    running = kind && kind !== running?.kind ? { kind, at } : null;
    for (const speaker of speakers) {
      const button = $("time-" + speaker);
      const active = running?.kind === speaker;
      button.setAttribute("aria-pressed", active);
      button.textContent =
        (active ? "Stop " : "Time ") +
        (speaker === "candidate" ? "my answer" : "interviewer");
    }
    clock();
  }
  for (const kind of speakers) $("time-" + kind).onclick = () => switchTo(kind);

  function stop() {
    if (running?.kind !== "pause") switchTo(null);
  }

  function pause(paused) {
    switchTo(paused ? "pause" : null);
    for (const speaker of speakers) $("time-" + speaker).disabled = paused;
  }

  function turn({ index, part }) {
    if (!data) return;
    stop();
    current = data.turns.find((t) => t.index === index && t.part === part);
    if (!current) {
      current = { index, part, at: elapsed(), answered_at: null, change: null };
      data.turns.push(current);
    }
    choice.value = current.change?.kind || "";
    $("report-note").hidden = !choice.value;
    $("report-reason").value = current.change?.reason || "";
  }

  function advance(answered) {
    if (!data) return;
    stop();
    if (answered) current.answered_at ??= elapsed();
  }

  choice.onchange = () => {
    $("report-note").hidden = !choice.value;
    current.change = choice.value
      ? { kind: choice.value, at: elapsed(), reason: $("report-reason").value }
      : null;
  };
  $("report-reason").oninput = (event) => {
    current.change.reason = event.target.value;
  };

  function addInterval([kind, start, end]) {
    const row = make("div", null, "report-interval");
    const role = make("select");
    role.setAttribute("aria-label", "Interval type");
    for (const [value, label] of [
      ["interviewer", "Interviewer"],
      ["candidate", "My answer"],
      ["pause", "Pause"],
    ])
      role.add(new Option(label, value));
    role.value = kind;
    row.append(role);
    for (const [label, value] of [
      ["Start", start],
      ["End", end],
    ]) {
      const input = make("input");
      Object.assign(input, {
        type: "number",
        min: 0,
        max: duration,
        step: 0.001,
        placeholder: label,
        value,
        required: true,
      });
      input.setAttribute("aria-label", label + " in seconds");
      const caption = make("label", label + " (s)");
      caption.append(input);
      row.append(caption);
    }
    const remove = make("button", "Remove");
    remove.type = "button";
    remove.onclick = () => {
      row.remove();
      invalidate();
    };
    row.append(remove);
    $("report-intervals").append(row);
    invalidate();
  }
  $("report-add").onclick = () => addInterval(["candidate", "", ""]);

  function ratingControl(turn, question, title, decision) {
    const group = make("div", null, "report-rating");
    const label = make("label", "Content rating (optional)");
    const rating = make("select");
    rating.setAttribute("aria-label", "Content rating for " + title);
    rating.add(new Option("Unrated", ""));
    rating.add(new Option("Met", "met"));
    rating.add(new Option("Partial", "partial"));
    rating.add(new Option("Unmet", "unmet"));
    label.append(rating);
    const criteria = make("details");
    const list = make("ul");
    for (const point of question.rubric) list.append(make("li", point));
    const prompt = turn.part
      ? question.followUps[turn.part - 1].prompt
      : question.prompt;
    criteria.append(
      make("summary", "Question and rubric"),
      make("p", prompt),
      list,
    );
    group.append(label, criteria);
    function update() {
      const retained =
        decision.value === "keep" ||
        (decision.value === "request" && turn.change.kind !== "scrap");
      group.hidden = rating.disabled = !retained;
      if (!retained) rating.value = "";
    }
    decision.addEventListener("change", update);
    update();
    return group;
  }

  function decision(turn, question) {
    const { index, part, change } = turn;
    const title =
      "Question " + (index + 1) + (part ? " · Follow-up " + part : "");
    const row = make("div", null, "report-question");
    const label = make("label", title + " · " + question.topic);
    const select = make("select", null, "report-disposition");
    select.required = true;
    if (change) {
      const text = [...choice.options].find(
        (o) => o.value === change.kind,
      ).text;
      select.add(new Option(text + " · " + timeLabel(change.at), "request"));
    } else select.add(new Option("Choose a decision", ""));
    select.add(new Option(change ? "Keep without request" : "Keep", "keep"));
    select.add(
      new Option(change ? "Discard without request" : "Discard", "scrap"),
    );
    label.append(select);
    row.append(label);
    if (change) {
      const reason = make("input");
      reason.setAttribute("aria-label", "Change reason for " + title);
      Object.assign(reason, {
        value: change.reason,
        maxLength: 240,
        required: true,
        placeholder: "Reason for this change",
        autocomplete: "off",
      });
      select.onchange = () => {
        reason.hidden = reason.disabled = select.value !== "request";
      };
      row.append(reason);
    } else {
      row.append(
        make(
          "small",
          turn.answered_at === null ? "No answer marked" : "Free-form answer",
        ),
      );
    }
    if (catalog.question_ratings && turn.answered_at !== null)
      row.append(ratingControl(turn, question, title, select));
    $("report-questions").append(row);
  }

  function finish(entry) {
    if (!data) return;
    switchTo(null);
    const end = Date.now();
    duration = (end - started) / 1000;
    data.stopped_at = new Date(end).toISOString();
    $("report-length").textContent =
      "Elapsed " +
      timeLabel(Math.round(duration)) +
      " · " +
      duration +
      " seconds · " +
      data.timezone;
    for (const interval of data.intervals) addInterval(interval);
    for (const item of data.turns) decision(item, entry.questions[item.index]);
    form.hidden = false;
  }

  function review() {
    const intervals = [...$("report-intervals").children].map((row) => {
      const role = row.querySelector("select");
      const [start, end] = row.querySelectorAll("input");
      if (end.valueAsNumber <= start.valueAsNumber)
        throw new Error("Each interval must end after it starts.");
      return [role.value, start.valueAsNumber, end.valueAsNumber];
    });
    const turns = data.turns.map((item, i) => {
      const row = $("report-questions").children[i];
      const value = row.querySelector(".report-disposition").value;
      const turn = { ...item, disposition: value, change: null };
      if (value === "request") {
        turn.change = {
          ...item.change,
          reason: row.querySelector("input").value.trim(),
        };
        turn.disposition = turn.change.kind === "scrap" ? "scrap" : "revise";
      }
      const rating = row.querySelector(".report-rating select:enabled")?.value;
      if (rating && turn.disposition !== "scrap") turn.rubric_result = rating;
      return turn;
    });
    return { ...data, intervals, turns, timing_reviewed: confirm.checked };
  }

  function offerReview(payload) {
    for (const { index, part, change } of payload.turns) {
      if (!change) continue;
      const question = "q" + (index + 1) + (part ? "-follow-" + part : "");
      const label = [...choice.options].find(
        (o) => o.value === change.kind,
      ).text;
      const title =
        "Question " + (index + 1) + (part ? " · Follow-up " + part : "");
      const row = make("div", null, "report-action");
      const text = make("div");
      text.append(
        make("strong", title + " · " + label),
        make("p", change.reason),
      );
      const button = make("button", "Send to review");
      button.type = "button";
      button.setAttribute("aria-label", "Send to review · " + title);
      button.onclick = async () => {
        button.disabled = true;
        try {
          const { id } = await request("send-change", {
            session_id: payload.session_id,
            question_id: question,
          });
          if (!row.isConnected) return;
          const sent = make("strong", "In review queue · #" + id);
          sent.setAttribute("role", "status");
          button.replaceWith(sent);
          await refresh();
        } catch (error) {
          if (!row.isConnected) return;
          button.disabled = false;
          report(error);
        }
      };
      row.append(text, button);
      $("report-actions").append(row);
      $("report-changes").hidden = false;
    }
  }

  form.oninput = (event) => {
    if (event.target === confirm) save.disabled = !confirm.checked;
    else invalidate();
  };
  form.onsubmit = async (event) => {
    event.preventDefault();
    const pending = data;
    save.disabled = true;
    try {
      const payload = review();
      const { pdf, content } = await request("report", payload);
      if (pending !== data) return;
      clear();
      preview = pdfURL(content);
      $("report-open").href = preview;
      $("report-saved").textContent =
        "~/Library/Application Support/Roleplay Desk/Practice/Reports/" + pdf;
      offerReview(payload);
      $("report-result").hidden = false;
      $("report-open").focus();
      await refresh();
    } catch (error) {
      if (pending === data) report(error);
    } finally {
      save.disabled = !confirm.checked;
    }
  };

  return {
    pdfURL,
    start,
    stop,
    pause,
    turn,
    advance,
    clock,
    finish,
    clear,
    enabled: () => !!data,
  };
})();
