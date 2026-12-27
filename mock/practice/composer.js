"use strict";

(() => {
  const root = $("composer-root");
  let dirty = false;
  let saving = false;

  function setDirty(value) {
    if (dirty === value) return;
    dirty = value;
    // Only the edited flag goes to the native title bar and close prompt.
    window.webkit?.messageHandlers?.interviewEdited?.postMessage(value);
  }

  function field(label, name, limit, rows = 0) {
    const wrap = make("label", null, "composer-field");
    const input = document.createElement(rows ? "textarea" : "input");
    input.name = name;
    input.required = true;
    input.maxLength = limit;
    if (rows) input.rows = rows;
    wrap.append(make("span", label), input);
    return wrap;
  }

  function button(label, action, kind = "") {
    const node = make("button", label, kind);
    node.type = "button";
    node.onclick = action;
    return node;
  }

  function intro(title, description) {
    const block = make("div", null, "intro");
    block.append(
      make("span", "New hypothetical scenario", "label"),
      make("h1", title),
      make("p", description),
    );
    return block;
  }

  function cancel() {
    if (canLeave()) view("library");
  }

  function canLeave() {
    if (saving || (dirty && !window.confirm("Discard this unsaved interview?")))
      return false;
    root.replaceChildren();
    setDirty(false);
    return true;
  }

  document.querySelector("nav").addEventListener(
    "click",
    (event) => {
      if (
        !$("compose").hidden &&
        event.target.closest("button") &&
        !canLeave()
      ) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    },
    true,
  );

  window.addEventListener("beforeunload", (event) => {
    if (dirty) {
      event.preventDefault();
      event.returnValue = true;
    }
  });

  function renumber(rounds) {
    const count = rounds.children.length;
    Array.from(rounds.children).forEach((round, index) => {
      round.querySelector("legend").textContent = `Round ${index + 1}`;
      const [up, down, remove] = round.querySelectorAll("button");
      up.disabled = index === 0;
      down.disabled = index === count - 1;
      remove.disabled = count === 1;
    });
  }

  function appendRound(rounds) {
    const card = make("fieldset", null, "composer-round");
    card.append(
      make("legend"),
      field("Topic", "topic", 100),
      field("Main question", "prompt", 800, 3),
      field("Example answer", "answer", 2400, 3),
    );
    for (const part of [1, 2]) {
      const pair = make("div", null, "composer-follow-up");
      pair.append(
        field(`Follow-up ${part} question`, "prompt" + part, 600, 3),
        field(`Follow-up ${part} example answer`, "answer" + part, 1600, 3),
      );
      card.append(pair);
    }
    const rubric = field("Rubric criteria, one per line", "rubric", 6 * 321, 2);
    rubric.append(
      make("small", "List 2 to 6 distinct checks, up to 320 characters each."),
    );
    const actions = make("div", null, "actions composer-round-actions");
    function change(focus) {
      setDirty(true);
      renumber(rounds);
      focus.elements.topic.focus();
    }
    actions.append(
      button("Move up", () => {
        card.previousElementSibling.before(card);
        change(card);
      }),
      button("Move down", () => {
        card.nextElementSibling.after(card);
        change(card);
      }),
      button("Remove round", () => {
        if (
          Array.from(card.elements).some((field) => field.value.trim()) &&
          !window.confirm("Remove this round and its answers?")
        )
          return;
        const focus = card.nextElementSibling || card.previousElementSibling;
        card.remove();
        change(focus);
      }),
    );
    card.append(rubric, actions);
    rounds.append(card);
    renumber(rounds);
    return card;
  }

  function value(input) {
    const text = input.value.trim();
    if (!text) {
      input.focus();
      throw new Error(
        "Fill in every question, answer and rubric before reviewing.",
      );
    }
    return text;
  }

  function readRound(round, index) {
    const fields = round.elements;
    const topic = value(fields.topic);
    const prompt = value(fields.prompt);
    const answer = value(fields.answer);
    const followUps = [1, 2].map((part) => ({
      prompt: value(fields["prompt" + part]),
      answer: value(fields["answer" + part]),
    }));
    const prompts = [prompt, ...followUps.map((item) => item.prompt)];
    if (new Set(prompts.map((text) => text.toLowerCase())).size !== 3)
      throw new Error(`Use three different questions in round ${index + 1}.`);
    const rubric = value(fields.rubric)
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean);
    if (
      rubric.length < 2 ||
      rubric.length > 6 ||
      new Set(rubric).size !== rubric.length ||
      rubric.some((text) => text.length > 320)
    )
      throw new Error(
        `Round ${index + 1} needs 2 to 6 distinct rubric criteria of up to 320 characters each.`,
      );
    return { topic, prompt, answer, followUps, rubric };
  }

  function reviewInterview(editor, data) {
    const preview = make("div", null, "surface composer-review");
    const count = data.questions.length;
    const header = make("div");
    header.append(
      make(
        "p",
        `${data.minutes} minutes · ${count} ${count === 1 ? "round" : "rounds"}`,
        "label",
      ),
      make("h2", data.title),
      make("p", data.summary),
    );
    preview.append(header);
    data.questions.forEach((round, index) => {
      const block = make("article", null, "composer-review-round");
      block.append(make("h3", `${index + 1}. ${round.topic}`));
      [round, ...round.followUps].forEach((turn, part) => {
        const pair = make("div", null, "composer-pair");
        const question = make("div");
        question.append(
          make("h4", part ? `Follow-up ${part}` : "Question"),
          make("p", turn.prompt),
        );
        const answer = make("div");
        answer.append(make("h4", "Example answer"), make("p", turn.answer));
        pair.append(question, answer);
        block.append(pair);
      });
      const list = make("ul");
      round.rubric.forEach((criterion) => list.append(make("li", criterion)));
      block.append(make("h4", "Rubric"), list);
      preview.append(block);
    });
    const actions = make("div", null, "actions composer-actions");
    actions.append(
      button("Back to editing", () => {
        $("error").hidden = true;
        editor.hidden = false;
        confirmation.remove();
        window.scrollTo(0, 0);
      }),
      button("Cancel", cancel),
      button(
        "Save scenario",
        async () => {
          if (saving) return;
          saving = true;
          for (const control of actions.children) control.disabled = true;
          try {
            const result = await request("compose", data);
            setDirty(false);
            root.replaceChildren();
            view("library");
            await library(result.id, result.revision);
          } catch (error) {
            report(error);
          } finally {
            saving = false;
            for (const control of actions.children) control.disabled = false;
          }
        },
        "primary",
      ),
    );
    preview.append(actions);
    const confirmation = make("div");
    confirmation.append(
      intro(
        "Review your interview",
        "Check each question, example answer and rubric. Saving adds a separate scenario to your local library.",
      ),
      preview,
    );
    editor.hidden = true;
    root.append(confirmation);
    window.scrollTo(0, 0);
  }

  $("compose-start").onclick = () => {
    const editor = make("div");
    const form = make("form", null, "surface composer-form");
    form.autocomplete = "off";
    const duration = make("label", null, "composer-field");
    const select = make("select");
    select.name = "minutes";
    for (const minutes of [30, 45, 60])
      select.add(
        new Option(
          `${minutes} minutes`,
          String(minutes),
          minutes === 45,
          minutes === 45,
        ),
      );
    duration.append(make("span", "Practice duration"), select);

    const basics = make("div", null, "composer-basics");
    basics.append(field("Scenario title", "title", 100), duration);
    const rounds = make("div", null, "composer-rounds");
    appendRound(rounds);
    appendRound(rounds);
    const add = button("Add round", () => {
      setDirty(true);
      appendRound(rounds).elements.topic.focus();
    });
    const actions = make("div", null, "actions composer-actions");
    const submit = make("button", "Review interview", "primary");
    submit.type = "submit";
    actions.append(button("Cancel", cancel), submit);
    form.append(
      basics,
      field("Scenario summary", "summary", 350, 2),
      rounds,
      add,
      actions,
    );
    form.oninput = () => {
      setDirty(true);
    };
    form.onsubmit = (event) => {
      event.preventDefault();
      $("error").hidden = true;
      try {
        const data = {
          title: value(form.elements.title),
          summary: value(form.elements.summary),
          minutes: Number(select.value),
          questions: Array.from(rounds.children, readRound),
        };
        if (new TextEncoder().encode(JSON.stringify(data)).length > 65536)
          throw new Error(
            "Shorten this interview to fit the 64 KiB local request limit.",
          );
        reviewInterview(editor, data);
      } catch (error) {
        report(error);
      }
    };
    editor.append(
      intro(
        "Compose an interview",
        "Create a local exercise with two follow-ups per round. Review it before saving.",
      ),
      form,
    );
    root.replaceChildren(editor);
    view("compose");
    form.elements.title.focus({ preventScroll: true });
  };
})();
