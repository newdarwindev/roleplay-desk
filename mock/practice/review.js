"use strict";

const decision = $("decision");
const fields = decision.elements;
let suggestions, reviewing, reviewedPDF;
let queueView = 0;
const openRequest = (item) => ["pending", "deferred"].includes(item.status);
const scenarioName = (id) =>
  catalog.entries.find((entry) => entry.id === id)?.title;

const compareDialog = make("dialog", null, "revision-compare");
compareDialog.id = "compare-revisions-dialog";
compareDialog.setAttribute("aria-labelledby", "compare-title");
compareDialog.addEventListener("close", () => {
  compareDialog.replaceChildren();
  compareDialog.returnFocus?.focus();
});
document.body.append(compareDialog);

function compareList(items) {
  const list = make("ul");
  for (const item of items) list.append(make("li", item));
  return list;
}

function editionTurn(entry, index, part) {
  const question = entry.questions[index];
  if (!question) return null;
  const turn = part === 0 ? question : question.followUps?.[part - 1];
  if (
    !turn ||
    typeof turn.prompt !== "string" ||
    typeof turn.answer !== "string"
  )
    return null;
  return { turn, rubric: question.rubric };
}

function renderComparison(metadata) {
  compareDialog.replaceChildren();
  const heading = make("h2", "Question revision comparison");
  heading.id = "compare-title";
  const close = make("button", "Close");
  close.type = "button";
  close.dataset.testid = "compare-close";
  close.onclick = () => compareDialog.close();
  const head = make("div", null, "compare-head");
  head.append(heading, close);
  compareDialog.append(head, make("p", metadata.turnLabel, "compare-turn"));
  const editions = make("div", null, "compare-editions");
  for (const [label, revision] of [
    ["Original edition", metadata.originalRevision],
    ["Approved edition", metadata.approvedRevision],
  ]) {
    const panel = make("section", null, "compare-edition");
    panel.append(make("h3", `${label} · Revision ${revision}`));
    panel.dataset.edition =
      label === "Original edition" ? "original" : "approved";
    editions.append(panel);
  }
  const [oldPanel, newPanel] = editions.children;
  const oldData = metadata.originalData;
  const newData = metadata.approvedData;
  const shared = make("div", null, "compare-shared");
  for (const [label, before, after, render] of [
    [
      "Prompt",
      oldData.turn.prompt,
      newData.turn.prompt,
      (value) => make("p", value),
    ],
    [
      "Model answer",
      oldData.turn.answer,
      newData.turn.answer,
      (value) => make("p", value),
    ],
    ["Rubric", oldData.rubric, newData.rubric, compareList],
  ]) {
    const changed = JSON.stringify(before) !== JSON.stringify(after);
    if (changed) {
      for (const [panel, value, edition] of [
        [oldPanel, before, "original"],
        [newPanel, after, "approved"],
      ]) {
        const field = make("section", null, "compare-change");
        field.dataset.field = label.toLowerCase().replaceAll(" ", "-");
        field.append(
          make("h4", label),
          make(
            "span",
            edition === "original" ? "Original" : "Approved",
            "compare-label",
          ),
          render(value),
        );
        panel.append(field);
      }
    } else {
      const field = make("section", null, "compare-same");
      field.dataset.field = label.toLowerCase().replaceAll(" ", "-");
      field.append(
        make("h4", label),
        render(before),
        make("p", "Unchanged in both editions", "compare-note"),
      );
      shared.append(field);
    }
  }
  compareDialog.append(editions);
  if (shared.childElementCount) compareDialog.append(shared);
  compareDialog.showModal();
  close.focus();
}

async function compareApproved(item, button) {
  const owner =
    item.edit &&
    suggestions.find((candidate) => candidate.id === item.edit.owner);
  const part = item.edit?.edited_part;
  if (
    !owner ||
    owner.status !== "approved" ||
    !owner.result ||
    !Number.isInteger(part) ||
    !Number.isInteger(item.edit.question_index)
  )
    return;
  const viewAtStart = queueView;
  button.disabled = true;
  try {
    const [originalEntry, approvedEntry] = await Promise.all([
      request("scenario", { id: item.scenario, revision: item.revision }),
      request("scenario", {
        id: owner.result,
        revision: owner.result_revision,
      }),
    ]);
    if (
      !button.isConnected ||
      reviewing !== item ||
      queueView !== viewAtStart ||
      !compareDialog.isConnected
    )
      return;
    const index = item.edit.question_index;
    const original = editionTurn(originalEntry, index, part);
    const approved = editionTurn(approvedEntry, index, part);
    if (
      !original ||
      !approved ||
      originalEntry.id !== item.scenario ||
      originalEntry.revision !== item.revision ||
      approvedEntry.id !== owner.result ||
      approvedEntry.revision !== owner.result_revision
    ) {
      throw new Error(
        "The requested turn is unavailable in one of these editions.",
      );
    }
    const turnLabel =
      part === 0
        ? `Question ${index + 1}`
        : `Question ${index + 1} · Follow-up ${part}`;
    compareDialog.returnFocus = button;
    renderComparison({
      turnLabel,
      originalRevision: item.revision,
      approvedRevision: owner.result_revision,
      originalData: original,
      approvedData: approved,
    });
  } catch (error) {
    if (button.isConnected && reviewing === item && queueView === viewAtStart)
      report(error);
  } finally {
    if (button.isConnected) button.disabled = false;
  }
}

function decisionFields() {
  const action = fields.namedItem("action").value;
  for (const group of ["merge", "revision", "new", "exercise", "edit"]) {
    const shown = {
      edit: action === "edit",
      merge: action === "merge",
      revision: action === "revise",
      new: action === "new",
      exercise: action === "new" || action === "revise",
    }[group];
    const container = $(group + "-fields");
    container.hidden = container.disabled = !shown;
  }
  $("apply").textContent =
    {
      edit: "Approve revised question",
      new: "Approve new scenario",
      revise: "Approve new revision",
      merge: "Merge suggestions",
      defer: "Defer suggestion",
      reject: "Reject suggestion",
    }[action] || "Apply decision";
}

function editFields() {
  const part = Number(fields.part.value);
  const turn = reviewing.edit.targets.find((t) => t.part === part);
  fields.replacement.maxLength = part ? 600 : 800;
  fields.example.maxLength = part ? 1600 : 2400;
  fields.replacement.value = turn.prompt;
  fields.example.value = turn.answer;
}

function sameRequest(a, b) {
  if (!a.edit || !b.edit) return !a.edit && !b.edit;
  return (
    a.scenario === b.scenario &&
    ["question_index", "part", "kind"].every(
      (key) => a.edit[key] === b.edit[key],
    )
  );
}

function editionButton(id, revision, text) {
  const button = make("button", text + " · r" + revision);
  button.onclick = () => library(id, revision).catch(report);
  return button;
}

function updatedReport(item) {
  const button = make("button", "Refresh daily PDF");
  button.onclick = async () => {
    button.disabled = true;
    try {
      const { content, pdf } = await request("review-report", {
        suggestion: item.id,
      });
      if (!button.isConnected || item !== reviewing) return;
      const link = make("a", "Open " + pdf);
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      reviewedPDF = link.href = dailyReport.pdfURL(content);
      button.replaceWith(link);
      link.focus();
    } catch (error) {
      button.disabled = false;
      report(error);
    }
  };
  return button;
}

function clearReviewedPDF() {
  if (reviewedPDF) URL.revokeObjectURL(reviewedPDF);
  reviewedPDF = null;
}

function showSuggestion(item) {
  clearReviewedPDF();
  reviewing = item;
  for (const el of $("queue").querySelectorAll("button"))
    el.setAttribute("aria-pressed", el.dataset.id === String(item.id));
  const summary = $("suggestion");
  summary.replaceChildren(
    make(
      "span",
      "#" + item.id + " · " + item.status + " · " + item.created + " UTC",
      "label",
    ),
    make("h2", item.request),
    make("h3", scenarioName(item.scenario) + " · Revision " + item.revision),
    make("p", item.question),
  );
  if (item.topic) summary.append(make("p", "Topic · " + item.topic));
  if (item.rationale)
    summary.append(make("p", "Rationale · " + item.rationale));
  if (item.merged_into)
    summary.append(make("p", "Merged into #" + item.merged_into));
  for (const merged of suggestions.filter((s) => s.merged_into === item.id))
    summary.append(
      make("p", "Includes #" + merged.id + " · " + merged.request),
    );
  const owner = item.edit
    ? suggestions.find((s) => s.id === item.edit.owner)
    : item;
  if (item.edit) {
    summary.append(
      make(
        "small",
        "Requested " + new Date(item.edit.requested_at).toLocaleString(),
      ),
      make("p", item.edit.session_id + " / " + item.edit.event_id),
      editionButton(item.scenario, item.revision, "Open original"),
    );
    if (owner !== item)
      summary.append(
        make("p", "Decision on #" + owner.id + " · " + owner.status),
      );
    if (item.edit.decided_at)
      summary.append(make("p", "Reviewed " + item.edit.decided_at + " UTC"));
    if (catalog.reports) summary.append(updatedReport(item));
  }
  if (owner.result && owner.status === "approved")
    summary.append(
      make(
        "strong",
        "Approved · " +
          scenarioName(owner.result) +
          " · Revision " +
          owner.result_revision,
      ),
      editionButton(owner.result, owner.result_revision, "Open approved"),
    );
  if (
    item.edit &&
    owner.status === "approved" &&
    owner.result &&
    Number.isInteger(item.edit.edited_part)
  ) {
    const compare = make("button", "Compare revisions", "compare-trigger");
    compare.id = "compare-revisions";
    compare.type = "button";
    compare.setAttribute("aria-haspopup", "dialog");
    compare.onclick = () => compareApproved(item, compare);
    summary.append(compare);
  }
  decision.hidden = !openRequest(item);
  if (decision.hidden) return;
  decision.reset();
  const action = fields.namedItem("action");
  for (const option of action.options) {
    if (["edit", "new", "revise"].includes(option.value)) {
      const blocked = (option.value === "edit") !== Boolean(item.edit);
      option.disabled = option.hidden = blocked;
    }
  }
  if (item.edit) {
    $("edit-base").textContent =
      "Editing the latest edition · Revision " + item.edit.revision;
    fields.part.replaceChildren(
      ...item.edit.targets.map(
        ({ part }) =>
          new Option(part ? "Follow-up " + part : "Main question", part),
      ),
    );
    fields.part.onchange = editFields;
    fields.criteria.value = item.edit.rubric.join("\n");
    editFields();
  }
  const targets = suggestions.filter(
    (s) => openRequest(s) && s.id !== item.id && sameRequest(item, s),
  );
  fields.target.replaceChildren(new Option("Choose a duplicate", ""));
  for (const target of targets)
    fields.target.add(
      new Option("#" + target.id + " · " + target.request, target.id),
    );
  fields.namedItem("action").querySelector('[value="merge"]').disabled =
    targets.length === 0;
  fields.scenario.replaceChildren();
  for (const entry of catalog.entries)
    fields.scenario.add(
      new Option(
        entry.title + " · Revision " + entry.revision,
        entry.id,
        false,
        entry.id === item.scenario,
      ),
    );
  fields.topic.value = item.topic;
  fields.prompt.value = item.request;
  decisionFields();
}

function renderQueue(focusId) {
  setSavedView(false);
  const pending = $("filter").value === "open";
  const items = suggestions.filter((item) => pending === openRequest(item));
  const list = $("queue");
  list.replaceChildren();
  $("detail").hidden = !items.length;
  if (!items.length) {
    list.append(
      make(
        "p",
        pending
          ? "No suggestions to review. Use “Suggest new scenario” during practice."
          : "No decisions yet.",
      ),
    );
    return;
  }
  for (const item of items) {
    const button = make("button", null, "choice");
    button.dataset.id = item.id;
    button.append(
      make("small", "#" + item.id + " · " + item.status),
      make("span", item.request),
    );
    button.onclick = () => {
      showSuggestion(item);
      if (matchMedia("(max-width: 760px)").matches)
        $("detail").scrollIntoView();
    };
    list.append(button);
  }
  showSuggestion(items.find((item) => item.id === focusId) || items[0]);
}

function closeReview() {
  queueView++;
  clearReviewedPDF();
  reviewing = null;
  $("queue").replaceChildren();
  $("suggestion").replaceChildren();
  $("detail").hidden = $("decision").hidden = true;
}

function setSavedView(saved) {
  closeReview();
  $("notice").textContent = "";
  $("queue-title").textContent = saved ? "Saved requests" : "Review queue";
  $("saved-toggle").textContent = saved ? "Back to queue" : "Saved requests";
  $("saved-toggle").setAttribute("aria-pressed", String(saved));
  $("filter").hidden = $("queue-intro").hidden = saved;
  $("saved-intro").hidden = !saved;
  $("saved-dates").hidden = true;
}

function showSaved(item, button, day) {
  for (const entry of $("queue").querySelectorAll("button"))
    entry.setAttribute("aria-pressed", String(entry === button));
  const send = make("button", "Send to review", "primary");
  send.type = "button";
  send.onclick = async () => {
    send.disabled = true;
    try {
      const { id } = await request("send-change", {
        session_id: item.session_id,
        question_id: item.question_id,
      });
      if (!send.isConnected) return;
      await review(id);
    } catch (error) {
      if (!send.isConnected) return;
      send.disabled = false;
      report(error);
    }
  };
  $("detail").hidden = false;
  $("suggestion").replaceChildren(
    make("span", day + " · " + item.time, "label"),
    make("h2", item.request),
    make("h3", scenarioName(item.scenario) + " · Revision " + item.revision),
    make("p", item.question),
    make("p", "Reason · " + item.reason),
    send,
    editionButton(item.scenario, item.revision, "Open original"),
  );
}

async function savedRequests(day) {
  setSavedView(true);
  const current = queueView;
  const list = $("queue");
  list.textContent = "Loading saved requests…";
  try {
    const result = await request("saved-changes", day ? { day } : {});
    if (current !== queueView) return;
    const dates = $("saved-day");
    dates.replaceChildren(...result.days.map((d) => new Option(d, d)));
    dates.value = result.day || "";
    $("saved-dates").hidden = !result.days.length;
    if (!result.items.length) {
      list.textContent = result.days.length
        ? "No requests left for this date. Choose another date."
        : "No unsent requests. Save a change in a daily practice report to see it here.";
      return;
    }
    list.replaceChildren();
    for (const item of result.items) {
      const button = make("button", null, "choice");
      const question =
        "Question " +
        (item.index + 1) +
        (item.part ? " · Follow-up " + item.part : "");
      button.append(
        make("small", scenarioName(item.scenario) + " · " + item.time),
        make("span", question + " · " + item.request),
        make("span", item.reason, "saved-reason"),
      );
      button.onclick = () => {
        showSaved(item, button, result.day);
        if (matchMedia("(max-width: 760px)").matches)
          $("detail").scrollIntoView();
      };
      list.append(button);
    }
    showSaved(result.items[0], list.firstElementChild, result.day);
  } catch (error) {
    if (current !== queueView) return;
    list.replaceChildren();
    report(error);
  }
}

async function review(focusId) {
  const current = ++queueView;
  await refresh();
  const items = await request("queue");
  if (current !== queueView) return;
  suggestions = items;
  const focus = suggestions.find((item) => item.id === focusId);
  if (focus) $("filter").value = openRequest(focus) ? "open" : "resolved";
  view("review");
  renderQueue(focusId);
  if (focus)
    $("notice").textContent = "Request #" + focus.id + " · " + focus.status;
}

$("saved-toggle").onclick = () => {
  if ($("filter").hidden) review().catch(report);
  else savedRequests();
};
$("saved-day").onchange = () => savedRequests($("saved-day").value);
$("review-tab").onclick = $("review-now").onclick = () => {
  $("filter").value = "open";
  review().catch(report);
};
$("filter").onchange = () => renderQueue();
fields.namedItem("action").onchange = decisionFields;

decision.onsubmit = async (event) => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(decision));
  const payload = { suggestion: reviewing.id, action: data.action };
  if (data.action === "edit") {
    Object.assign(payload, {
      revision: reviewing.edit.revision,
      part: Number(data.part),
      prompt: data.replacement,
      answer: data.example,
      rubric: data.criteria
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean),
    });
  }
  if (data.action === "merge") payload.target = Number(data.target);
  if (data.action === "new" || data.action === "revise") {
    payload.question = {
      topic: data.topic,
      prompt: data.prompt,
      answer: data.answer,
      followUps: [1, 2].map((n) => ({
        prompt: data["follow" + n],
        answer: data["reply" + n],
      })),
      rubric: data.rubric
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean),
    };
    if (data.action === "new") {
      payload.title = data.title;
      payload.summary = data.summary;
    } else {
      payload.id = data.scenario;
      payload.revision = catalog.entries.find(
        (s) => s.id === data.scenario,
      ).revision;
    }
  }
  $("apply").disabled = true;
  try {
    const result = await request("review", payload);
    if (result.status === "approved") {
      await library(result.result, result.revision);
      $("notice").textContent =
        "Approved · " + selected.title + " · Revision " + selected.revision;
    } else {
      await review();
      $("notice").textContent =
        "Suggestion #" + payload.suggestion + " " + result.status + ".";
    }
  } catch (error) {
    report(error);
  } finally {
    $("apply").disabled = false;
  }
};
