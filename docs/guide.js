"use strict";
const figures = Array.from(document.querySelectorAll("figure[data-shot]"));
const gallery = document.querySelector("#lightbox");
const picture = gallery.querySelector("img");
const label = document.querySelector("#caption");
let current = 0;
const asset = (fig) =>
  "https://raw.githubusercontent.com/newdarwindev/roleplay-desk/guide-media/" +
  fig.dataset.shot +
  ".png";
function preview(i) {
  current = (i + figures.length) % figures.length;
  const fig = figures[current];
  picture.alt = fig.querySelector("figcaption").textContent;
  picture.src = asset(fig);
  label.textContent =
    current + 1 + " / " + figures.length + "   ·   " + picture.alt;
  if (!gallery.open) gallery.showModal();
}
figures.forEach((fig, i) => {
  const button = document.createElement("button");
  const img = new Image();
  const title = fig.querySelector("figcaption").textContent;
  img.alt = title;
  img.src = asset(fig);
  if (i) img.loading = "lazy";
  else img.fetchPriority = "high";
  img.decoding = "async";
  button.type = "button";
  button.className = "screen";
  button.setAttribute("aria-label", "Enlarge screenshot. " + title);
  const tag = document.createElement("span");
  tag.textContent = fig.dataset.shot.startsWith("mac/")
    ? "Mac  ↗"
    : "Strix  ↗";
  button.append(img, tag);
  button.onclick = () => preview(i);
  fig.prepend(button);
});
document.querySelector("#prev").onclick = () => preview(current - 1);
document.querySelector("#next").onclick = () => preview(current + 1);
gallery.addEventListener("click", (e) => {
  if (e.target === gallery) gallery.close();
});
gallery.addEventListener("keydown", (e) => {
  if (e.key === "ArrowLeft") preview(current - 1);
  if (e.key === "ArrowRight") preview(current + 1);
});
const nav = Array.from(document.querySelectorAll(".toc a"));
const chapters = nav.map((a) => document.querySelector(a.hash));
function spy() {
  const i = chapters.findLastIndex(
    (s) => s.getBoundingClientRect().top < innerHeight * 0.32,
  );
  nav.forEach((link, j) => {
    if (j === i) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  });
}
addEventListener("scroll", spy, { passive: true });
addEventListener("resize", spy);
spy();

async function loadRecordings() {
  if (location.protocol === "file:") return;
  const status = document.querySelector("#replay-status");
  try {
    const response = await fetch("./replays/manifest.json", {
      cache: "no-store",
    });
    if (!response.ok) throw new Error("Missing recording manifest");
    const { run_url, artifact_url, runner, commit } = await response.json();
    if (!run_url || !runner || !commit)
      throw new Error("Incomplete recording manifest");
    for (const video of document.querySelectorAll("video[data-replay]")) {
      const path = "./replays/" + video.dataset.replay;
      video.poster = path + ".jpg";
      video.src = path + ".mp4";
    }
    document.querySelector("#replay-run").href = run_url;
    if (artifact_url)
      document.querySelector("#replay-artifact").href = artifact_url;
    document.querySelector("#replay-runner").textContent = runner;
    document.querySelector("#replay-commit").textContent = commit;
    status.textContent = "Three silent recordings. Select a video to play it.";
    status.classList.add("is-ready");
  } catch {
    status.textContent =
      "The recording details are unavailable. Try the download links below.";
  }
}
loadRecordings();
