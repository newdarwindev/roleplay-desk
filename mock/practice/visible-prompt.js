const visiblePromptPilot = (() => {
  const starterId = "ai-system-design";
  const starters = Object.freeze({ [starterId]: 4 });
  const selectButton = document.getElementById("visible-select");
  const root = document.getElementById("visible-pilot");
  if (!selectButton || !root)
    return Object.freeze({
      sync() {},
      spoken() {},
      reset() {},
      supports: () => false,
    });

  const status = document.createElement("p");
  status.className = "vp-status";
  status.setAttribute("aria-live", "polite");
  const candidateLabel = document.createElement("strong");
  candidateLabel.className = "vp-candidate-label";
  candidateLabel.textContent = "Visible question";
  const candidate = document.createElement("p");
  candidate.className = "vp-candidate";
  const controls = document.createElement("div");
  controls.className = "vp-controls";
  const confirmButton = document.createElement("button");
  confirmButton.type = "button";
  confirmButton.className = "primary";
  confirmButton.textContent = "Confirm question and show answer";
  const resetButton = document.createElement("button");
  resetButton.type = "button";
  resetButton.textContent = "Reset selection";
  controls.append(confirmButton, resetButton);
  root.replaceChildren(status, candidateLabel, candidate, controls);
  root.hidden = true;
  selectButton.hidden = true;

  let current = null;
  let selectedElement = null;
  let armed = false;
  let confirmed = false;
  let candidateText = "";
  let spokenKey = "";
  let spokenText = "";
  let observer = null;
  let areaHandler = null;
  let listenerElement = null;

  const canonical = (value) =>
    String(value ?? "")
      .normalize("NFKC")
      .trim()
      .replace(/\s+/gu, " ");

  const turnKey = (value) =>
    JSON.stringify([value.scenarioId, value.revision, value.index, value.part]);

  function supports(value) {
    return (
      !!value &&
      (Object.hasOwn(starters, value.scenarioId)
        ? value.revision === 1 &&
          value.questionCount === starters[value.scenarioId]
        : String(value.scenarioId).startsWith("custom-") &&
          value.revision >= 1) &&
      Number.isInteger(value.questionCount) &&
      value.questionCount > 0
    );
  }

  function visible(element) {
    if (!(element instanceof Element) || !element.isConnected) return false;
    const style = getComputedStyle(element);
    return (
      element.getClientRects().length > 0 &&
      style.display !== "none" &&
      style.visibility !== "hidden" &&
      style.visibility !== "collapse" &&
      element.getAttribute("aria-hidden") !== "true"
    );
  }

  function stopAreaWatch() {
    observer?.disconnect();
    observer = null;
    if (areaHandler && listenerElement) {
      listenerElement.removeEventListener("pointerdown", areaHandler);
      listenerElement.removeEventListener("keydown", areaHandler);
      listenerElement.classList.remove("vp-selecting");
    }
    areaHandler = null;
    listenerElement = null;
  }

  function showState(message, showCandidate = false) {
    status.textContent = message;
    candidateLabel.hidden = !showCandidate;
    candidate.hidden = !showCandidate;
    confirmButton.hidden = !showCandidate;
    confirmButton.disabled =
      !showCandidate || !current || candidateText !== current.expected;
    candidate.textContent = showCandidate ? candidateText : "";
    resetButton.hidden = !selectedElement && !armed;
    root.hidden = !message && !showCandidate;
  }

  function candidateChanged() {
    if (!selectedElement || !current) return;
    candidateText = canonical(selectedElement.innerText);
    confirmed = false;
    confirmButton.textContent = "Confirm question and show answer";
    if (!candidateText) {
      showState("The selected area has no visible question text yet.");
    } else if (candidateText !== current.expected) {
      showState(
        "The selected text does not match the active practice question. Review it, or reset and select the question area again.",
        true,
      );
    } else {
      showState(
        "Review the selected question, then confirm it to show the existing model answer. This will not advance practice.",
        true,
      );
    }
  }

  function selectArea() {
    stopAreaWatch();
    armed = false;
    selectedElement = current?.promptElement ?? null;
    if (!selectedElement || !visible(selectedElement)) {
      showState(
        "The current question area is not visible. Reset and try again when it is on screen.",
      );
      return;
    }
    observer?.disconnect();
    observer = new MutationObserver(candidateChanged);
    observer.observe(selectedElement, {
      subtree: true,
      childList: true,
      characterData: true,
    });
    candidateChanged();
    selectButton.textContent = "Question area selected";
    selectButton.setAttribute("aria-pressed", "true");
  }

  function armSelection() {
    if (!current || !visible(current.promptElement)) {
      showState("The active practice question is not visible.");
      return;
    }
    stopAreaWatch();
    selectedElement = null;
    confirmed = false;
    candidateText = "";
    armed = true;
    showState(
      "Now click the visible question area above or press Enter. Escape cancels selection.",
    );
    selectButton.textContent = "Select the question above…";
    selectButton.setAttribute("aria-pressed", "true");
    areaHandler = (event) => {
      if (event.type === "keydown") {
        if (event.key === "Escape") {
          event.preventDefault();
          clearSelection();
          selectButton.focus();
          return;
        }
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
      }
      selectArea();
      if (event.type === "keydown" && !confirmButton.disabled)
        confirmButton.focus();
    };
    listenerElement = current.promptElement;
    listenerElement.addEventListener("pointerdown", areaHandler);
    listenerElement.addEventListener("keydown", areaHandler);
    listenerElement.classList.add("vp-selecting");
    listenerElement.focus();
  }

  function clearSelection() {
    stopAreaWatch();
    selectedElement = null;
    armed = false;
    confirmed = false;
    candidateText = "";
    showState("Select the visible question area to begin.");
    resetButton.hidden = true;
    selectButton.textContent = "Select question area";
    selectButton.setAttribute("aria-pressed", "false");
  }

  selectButton.addEventListener("click", armSelection);
  resetButton.addEventListener("click", clearSelection);
  confirmButton.addEventListener("click", () => {
    if (!current || !selectedElement || !visible(selectedElement)) return;
    const latest = canonical(selectedElement.innerText);
    if (!latest || latest !== current.expected || latest !== candidateText) {
      candidateChanged();
      return;
    }
    confirmed = true;
    const key = turnKey(current);
    const spokenMatch = spokenKey === key && spokenText === latest;
    document.dispatchEvent(
      new CustomEvent("practice:visible-prompt-confirmed", {
        detail: {
          scenarioId: current.scenarioId,
          revision: current.revision,
          index: current.index,
          part: current.part,
          prompt: latest,
          spokenMatch,
        },
      }),
    );
    showState(
      spokenMatch
        ? "Question confirmed. The spoken and visible prompts share one answer."
        : "Question confirmed. The answer is available below.",
      true,
    );
    confirmButton.disabled = true;
    confirmButton.textContent = "Question confirmed";
    candidate.hidden = candidateLabel.hidden = true;
  });

  function reset() {
    stopAreaWatch();
    current = null;
    selectedElement = null;
    armed = false;
    confirmed = false;
    candidateText = "";
    spokenKey = "";
    spokenText = "";
    selectButton.hidden = true;
    selectButton.textContent = "Select question area";
    selectButton.setAttribute("aria-pressed", "false");
    root.hidden = true;
    status.textContent = "";
    candidate.textContent = "";
    candidate.hidden = true;
    candidateLabel.hidden = true;
    confirmButton.hidden = true;
    confirmButton.disabled = true;
    confirmButton.textContent = "Confirm question and show answer";
    resetButton.hidden = true;
  }

  return Object.freeze({
    supports,
    sync(value) {
      const valid =
        supports(value) &&
        Number.isInteger(value.index) &&
        value.index >= 0 &&
        value.index < value.questionCount &&
        Number.isInteger(value.part) &&
        value.part >= 0 &&
        Number.isInteger(value.followUpCount) &&
        value.followUpCount === 2 &&
        value.part <= value.followUpCount &&
        value.promptElement instanceof Element &&
        typeof value.prompt === "string";
      if (!valid) {
        reset();
        return;
      }
      const next = {
        scenarioId: value.scenarioId,
        revision: value.revision,
        index: value.index,
        part: value.part,
        questionCount: value.questionCount,
        followUpCount: value.followUpCount,
        promptElement: value.promptElement,
        expected: canonical(value.prompt),
      };
      const changedTurn = !current || turnKey(current) !== turnKey(next);
      const changedElement =
        (selectedElement && selectedElement !== next.promptElement) ||
        (armed && listenerElement && listenerElement !== next.promptElement);
      current = next;
      selectButton.hidden = false;
      if (changedElement) clearSelection();
      if (changedTurn) {
        confirmed = false;
        if (spokenKey !== turnKey(current)) {
          spokenKey = "";
          spokenText = "";
        }
        if (selectedElement === current.promptElement) candidateChanged();
        else {
          if (armed) clearSelection();
          selectButton.textContent = "Select question area";
          selectButton.setAttribute("aria-pressed", "false");
          root.hidden = true;
        }
      } else if (selectedElement === current.promptElement && !confirmed) {
        candidateChanged();
      }
    },
    spoken(value) {
      if (
        !current ||
        value?.scenarioId !== current.scenarioId ||
        turnKey(value) !== turnKey(current)
      )
        return false;
      const text = canonical(value.prompt);
      if (!text || text !== current.expected) return false;
      spokenKey = turnKey(current);
      spokenText = text;
      return (
        selectedElement === current.promptElement && candidateText === text
      );
    },
    reset,
  });
})();
window.visiblePromptPilot = visiblePromptPilot;
