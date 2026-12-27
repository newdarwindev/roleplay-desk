"use strict";

const $ = (id) => document.getElementById(id);
function launchKey() {
  const fragment = location.hash.slice(1);
  if (fragment) history.replaceState(null, "", location.pathname);
  try {
    if (!fragment) return sessionStorage.getItem("practice");
    sessionStorage.setItem("practice", fragment);
  } catch {}
  return fragment;
}
const key = launchKey();
let catalog;
let selected;
let selection = 0;

function make(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function report(error) {
  $("error").textContent = error?.message || "Practice request failed.";
  $("error").hidden = false;
  $("error").scrollIntoView({ block: "nearest" });
}

async function request(path, data = {}) {
  $("error").hidden = true;
  if (!key) throw new Error("Reopen the practice library to reconnect.");
  let response;
  try {
    response = await fetch("/" + path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Practice-Key": key },
      body: JSON.stringify(data),
    });
  } catch {
    throw new Error("Reopen the practice library to reconnect.");
  }
  if (response.status === 403)
    throw new Error("Reopen the practice library to reconnect.");
  if (!response.headers.get("content-type")?.includes("application/json"))
    throw new Error(
      "Could not process this request. Check its length and try again.",
    );
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Practice request failed.");
  return result;
}

function view(name) {
  if (!$("insights").hidden && name !== "insights")
    window.practiceInsights?.close();
  if (!$("training").hidden && name !== "training")
    window.practiceDisplay?.close();
  if (!$("complete").hidden && name !== "complete") dailyReport.clear();
  if (!$("review").hidden && name !== "review") closeReview();
  for (const section of document.querySelectorAll("main > section"))
    section.hidden = section.id !== name;
  document.querySelector("nav").hidden = name === "training";
  $("clock").hidden = name !== "training";
  for (const id of ["library", "review", "insights"])
    $(id + "-tab").setAttribute("aria-current", name === id ? "page" : "false");
  $("notice").textContent = "";
  $("error").hidden = true;
  window.scrollTo(0, 0);
}

function updatePlan() {
  if (!selected) return;
  const minutes = Number($("setup").elements.minutes.value);
  const perQuestion = minutes / selected.questions.length;
  $("plan").textContent =
    `About ${Number(perQuestion.toFixed(1))} min per round · ${minutes === 60 ? "both follow-ups" : "one follow-up with an alternate"}`;
  $("narration-label").textContent =
    $("setup").elements.mode.value === "rehearsal"
      ? "Read questions and answers aloud, then wait for me"
      : "Read questions aloud and wait for my answer";
}

async function choose(entry, revision = entry.revision) {
  const current = ++selection;
  $("start").disabled = true;
  const item = await request("scenario", { id: entry.id, revision });
  if (current !== selection) return;
  selected = item;
  if ([30, 45, 60].includes(item.minutes))
    $("setup").elements.minutes.value = String(item.minutes);
  for (const button of $("choices").querySelectorAll("button"))
    button.setAttribute("aria-pressed", String(button.dataset.id === item.id));
  $("title").textContent = item.title;
  $("summary").textContent = item.summary;
  $("kind").textContent =
    item.id === "ai-system-design" ? "Starter scenario" : "Your scenario";
  const versions = $("revision");
  versions.replaceChildren();
  for (let rev = item.revision; rev > 0; rev--)
    versions.add(new Option("Revision " + rev, rev, false, rev === revision));
  versions.onchange = () => choose(entry, Number(versions.value)).catch(report);
  $("question-count").textContent =
    `${item.questions.length} ${item.questions.length === 1 ? "round" : "rounds"} · View topics`;
  $("topics").replaceChildren(
    ...item.questions.map((question) => make("li", question.topic)),
  );
  updatePlan();
  $("start").disabled = false;
}

function scenarioButton(entry) {
  const button = make("button", null, "choice");
  button.type = "button";
  button.dataset.id = entry.id;
  button.setAttribute("aria-pressed", "false");
  button.append(make("span", entry.title));
  button.onclick = () =>
    choose(entry)
      .then(() => {
        if (matchMedia("(max-width: 760px)").matches)
          $("setup").scrollIntoView({ block: "start" });
      })
      .catch(report);
  return button;
}

async function refresh() {
  catalog = await request("catalog");
  $("report-option").hidden = !catalog.reports;
  $("insights-tab").hidden = !catalog.reports;
  $("saved-toggle").hidden = !catalog.reports;
  $("pending").textContent = catalog.pending || "";
}

async function library(id = selected?.id, revision) {
  await refresh();
  const entries = catalog.entries || [];
  const menu = $("choices");
  menu.replaceChildren();
  if (!entries.length) throw new Error("No practice scenarios are available.");
  menu.append(make("h3", "Scenarios"));
  for (const entry of entries) menu.append(scenarioButton(entry));
  const entry =
    entries.find((item) => item.id === id) ||
    entries.find((item) => item.id === "ai-system-design") ||
    entries[0];
  await choose(entry, revision || entry.revision);
  view("library");
}

$("setup").onchange = updatePlan;
$("library-tab").onclick = $("back").onclick = () => library().catch(report);
window.practiceRequest = request;
window.practiceView = view;
window.practiceLibrary = library;

library().catch(report);
