"use strict";
(() => {
  const message = at("shortcut-note");
  let clear,
    keys,
    selected = 0,
    version;
  const onMac = location.protocol === "http:" || location.protocol === "https:";
  const prefix = onMac ? "⌃⌥" : "Ctrl Alt ";
  const key = (action, letter) =>
    !keys || keys.includes(action) ? prefix + letter : "In use";

  window.shortcutNote = (text) => {
    clearTimeout(clear);
    if (!text) {
      message.hidden = true;
      message.textContent = "";
      return;
    }
    message.hidden = false;
    message.textContent =
      text === "Copied"
        ? "Copied  ·  " +
          key("next", "N") +
          " next word  ·  " +
          key("edit", "M") +
          " edit selection"
        : text;
    clear = setTimeout(() => {
      message.hidden = true;
    }, 2800);
  };
  window.showKeys = (available) => {
    keys = available;
    at("reset-problem").querySelector("kbd").textContent = key("reset", "P");
    window.syncShortcuts();
  };

  function select(index) {
    selected = index;
    for (const box of answer.querySelectorAll(".example")) {
      const active =
        samples.length > 1 && Number(box.dataset.example) === index;
      box.classList.toggle("target", active);
    }
  }
  for (const eventName of ["pointerdown", "focusin"]) {
    answer.addEventListener(eventName, (event) => {
      const box = event.target.closest(".example");
      if (!event.isTrusted || !box || !runnable()) return;
      select(Number(box.dataset.example));
      if (onMac) window.selectCompanion?.(selected);
    });
  }
  window.selectedExample = (action) => {
    if (
      !runnable() ||
      document.querySelector("dialog[open]") ||
      !samples.length
    )
      return null;
    if (action === "run" && !runners.has(samples[selected]?.language))
      return null;
    return selected;
  };

  async function allow(event) {
    if (!event.isTrusted || !runnable() || onMac || !latest?.session) return;
    const requested = !latest.macEnabled;
    const ok = await window.authorizeMac(latest.session, requested);
    if (!ok) window.shortcutNote("Take changed");
    else
      window.shortcutNote(
        requested
          ? "Mac execution enabled until reset or stop"
          : "Mac execution off for custom programs",
      );
  }

  window.installShortcuts = () => {
    if (version !== lastQuestion) {
      version = lastQuestion;
      selected = 0;
    }
    if (selected >= samples.length) selected = 0;
    select(selected);
    for (const box of answer.querySelectorAll(".example")) {
      box.tabIndex = 0;
      const run = box.querySelector('[data-action="run"]');
      if (run && !onMac && window.authorizeMac) {
        const toggle = document.createElement("button");
        toggle.type = "button";
        toggle.className = "allow-mac";
        toggle.append(glyph("Laptop"), document.createElement("span"));
        toggle.onclick = allow;
        box.querySelector('[data-action="copy"]').before(toggle);
      }
      for (const button of box.querySelectorAll("[data-action]")) {
        const copy = button.dataset.action === "copy";
        button.setAttribute(
          "aria-keyshortcuts",
          "Control+Alt+" + (copy ? "C" : "E"),
        );
        const hint = document.createElement("kbd");
        hint.setAttribute("aria-hidden", "true");
        button.append(hint);
      }
    }
    window.syncShortcuts();
  };
  window.syncShortcuts = () => {
    for (const button of answer.querySelectorAll(".allow-mac")) {
      const enabled = latest?.macEnabled === true;
      button.hidden = !runnable() || !latest?.session || !!latest.stopped;
      button.setAttribute("aria-pressed", String(enabled));
      button.title =
        "Allow this take’s Mac to run custom programs in the isolated terminal until reset or stop. Bundled Python examples are preapproved.";
      button.lastElementChild.textContent = enabled
        ? "Mac enabled"
        : "Allow Mac";
    }
    for (const button of answer.querySelectorAll("button[data-action]")) {
      const kbd = button.querySelector("kbd");
      if (!kbd || !runnable()) continue;
      const index = Number(button.closest(".example").dataset.example);
      const copy = button.dataset.action === "copy";
      const example = latest.examples?.[index];
      const available = !onMac || (example && (copy || example.allowed));
      if (onMac) button.disabled = !available;
      button.title = copy
        ? "Copy this snippet · " +
          key("next", "N") +
          " next word · " +
          key("edit", "M") +
          " edit selection"
        : available
          ? "Execute in a new isolated terminal on Strix"
          : "For custom programs, select Allow Mac on Strix";
      kbd.textContent = available
        ? key(copy ? "copy" : "run", copy ? "C" : "E")
        : "Allow on Strix";
    }
  };
})();
