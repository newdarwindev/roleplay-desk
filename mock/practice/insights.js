"use strict";

window.practiceInsights = (() => {
  const picker = $("insights-day");
  const body = $("insights-body");
  const previews = new Set();
  let generation = 0;

  function releasePreviews() {
    for (const url of previews) URL.revokeObjectURL(url);
    previews.clear();
  }
  function close() {
    generation++;
    releasePreviews();
    body.replaceChildren();
  }

  function dateText(
    day,
    options = { day: "numeric", month: "short", year: "numeric" },
  ) {
    return new Date(day + "T00:00:00Z").toLocaleDateString("en-GB", {
      ...options,
      timeZone: "UTC",
    });
  }

  function duration(seconds) {
    if (seconds == null) return "—";
    const n = Math.round(seconds);
    if (seconds > 0 && n === 0) return "<1s";
    const parts = [Math.floor(n / 3600), Math.floor(n / 60) % 60, n % 60];
    return (
      parts
        .map((v, i) => (v ? v + ["h", "m", "s"][i] : ""))
        .filter(Boolean)
        .join(" ") || "0s"
    );
  }

  function totals(trend) {
    const available = trend.filter((point) => point.available);
    const sum = (name) =>
      available.reduce((total, point) => total + point[name], 0);
    const stats = make("dl", null, "ip-stats");
    for (const [label, value] of [
      ["Active practice", duration(sum("active_seconds"))],
      ["Speaking", duration(sum("speaking_seconds"))],
      ["Retained answers", sum("retained_attempts")],
      ["Practice days", available.length + " / 7"],
    ]) {
      const group = make("div");
      group.append(
        make("dt", label),
        make("dd", available.length ? value : "—"),
      );
      stats.append(group);
    }
    return stats;
  }

  function chart(trend, selectDay) {
    const section = make("section", null, "surface ip-chart");
    const head = make("div", null, "row");
    const legend = make("div", null, "ip-legend");
    legend.append(make("span", "Active"), make("span", "Speaking"));
    head.append(make("h2", "Training time"), legend);
    const graph = make("div", null, "ip-bars");
    const detail = make("p", null, "ip-detail");
    detail.id = "insights-detail";
    detail.setAttribute("role", "status");
    const scale = Math.max(1, ...trend.map((p) => p.active_seconds || 0));
    for (const point of trend) {
      const button = make("button", null, "ip-day");
      button.type = "button";
      const bars = make("span", null, "ip-pair");
      bars.setAttribute("aria-hidden", "true");
      if (point.available) {
        for (const value of [point.active_seconds, point.speaking_seconds]) {
          const bar = make("span");
          bar.style.height = (100 * value) / scale + "%";
          if (value > 0) bar.style.minHeight = "2px";
          bars.append(bar);
        }
      } else {
        bars.append(make("small", "—"));
      }
      const label = dateText(point.day);
      const summary =
        label +
        (point.available
          ? " · " +
            duration(point.active_seconds) +
            " active · " +
            duration(point.speaking_seconds) +
            " speaking · " +
            point.retained_attempts +
            " retained"
          : " · No practice recorded");
      button.setAttribute("aria-label", summary);
      button.title = summary;
      button.dataset.day = point.day;
      button.setAttribute("aria-pressed", "false");
      button.append(
        bars,
        make("span", dateText(point.day, { weekday: "short" })),
        make("span", String(Number(point.day.slice(-2)))),
      );
      button.onclick = () => {
        for (const child of graph.children)
          child.setAttribute("aria-pressed", String(child === button));
        detail.textContent = summary;
        selectDay(point.day);
      };
      graph.append(button);
    }
    graph.lastElementChild.setAttribute("aria-pressed", "true");
    detail.textContent = graph.lastElementChild.title;
    section.append(head, graph, detail);
    return section;
  }

  function reviews(data) {
    const section = make("section", null, "surface ip-topics");
    const counts = ["met", "partial", "unmet"].map((rating) =>
      data.trend.reduce((sum, p) => sum + (p.rubric[rating] || 0), 0),
    );
    const total = counts.reduce((a, b) => a + b, 0);
    const title = make("div", null, "row");
    title.append(
      make("h2", "Topics to revisit"),
      make("small", total + (total === 1 ? " rated answer" : " rated answers")),
    );
    section.append(title);
    if (total) {
      const labels = make("div", null, "ip-ratings");
      counts.forEach((n, i) =>
        labels.append(make("span", n + " " + ["met", "partial", "unmet"][i])),
      );
      section.append(labels);
    }
    if (!total)
      section.append(
        make(
          "p",
          "No reviewed ratings this week. Unrated answers and self-checks stay out of these results.",
        ),
      );
    else if (!data.weak_topics.length)
      section.append(
        make("p", "No linked topic has a partial or unmet rating this week."),
      );
    const sorted = [...data.weak_topics].sort(
      (a, b) =>
        b.unmet - a.unmet ||
        b.partial - a.partial ||
        a.topic.localeCompare(b.topic),
    );
    for (const item of sorted) {
      const row = make("div", null, "ip-topic");
      const info = make("div");
      const entry = catalog.entries.find((entry) => entry.id === item.scenario);
      info.append(
        make("strong", item.topic),
        make(
          "small",
          (entry?.title || item.scenario) +
            " · Revision " +
            item.revision +
            " · Question " +
            item.question_id.slice(1),
        ),
        make(
          "p",
          item.unmet +
            " unmet · " +
            item.partial +
            " partial · " +
            item.met +
            " met",
        ),
      );
      row.append(info);
      if (entry) {
        const open = make("button", "Open interview");
        open.onclick = () => library(entry.id, item.revision).catch(report);
        row.append(open);
      }
      section.append(row);
    }
    if (data.unmapped_ratings)
      section.append(
        make(
          "small",
          data.unmapped_ratings +
            (data.unmapped_ratings === 1 ? " rating has" : " ratings have") +
            " no verified topic link. Included in the totals only.",
        ),
      );
    return section;
  }

  function pdfList(data) {
    const section = make("section", null, "surface ip-reports");
    section.id = "saved-reports";
    section.append(make("h2", "Daily reports"), make("p", dateText(data.day)));
    if (!data.revisions.length) {
      section.append(
        make(
          "p",
          "No PDF saved for this date. Pick a day in the chart or choose another week.",
        ),
      );
      return section;
    }
    for (const item of [...data.revisions].reverse()) {
      const row = make("div", null, "ip-report");
      const meta = make("div");
      const label = "Revision " + item.revision;
      meta.append(make("strong", label + (item.original ? " · Original" : "")));
      if (item.generated_at) {
        const stamp = new Date(item.generated_at);
        if (!Number.isNaN(stamp.valueOf()))
          meta.append(
            make(
              "small",
              stamp.toLocaleString("en-GB", {
                dateStyle: "medium",
                timeStyle: "short",
                timeZone: data.timezone,
              }) +
                " · " +
                data.timezone,
            ),
          );
      }
      row.append(meta);
      if (!item.verified) {
        row.append(
          make(
            "small",
            "File missing or changed. Restore the saved copy.",
            "ip-missing",
          ),
        );
      } else {
        const load = make("button", "Preview PDF");
        load.setAttribute("aria-label", "Preview PDF · " + label);
        load.onclick = async () => {
          load.disabled = true;
          try {
            const { content, pdf } = await request("saved-pdf", {
              day: data.day,
              revision: item.revision,
            });
            if (!load.isConnected) return;
            const url = dailyReport.pdfURL(content);
            previews.add(url);
            const link = make("a", "Open PDF ↗");
            link.href = url;
            link.setAttribute("aria-label", "Open PDF · " + label);
            link.title = pdf;
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            load.replaceWith(link);
            link.focus();
          } catch (error) {
            if (load.isConnected) {
              load.disabled = false;
              report(error);
            }
          }
        };
        row.append(load);
      }
      section.append(row);
    }
    section.append(
      make(
        "small",
        "Choose Preview PDF, then Open PDF. Each revision stays unchanged.",
      ),
    );
    return section;
  }

  function render(data) {
    const dates = data.days;
    $("insights-picker").hidden = !dates.length;
    picker.replaceChildren(
      ...dates.map((day) => new Option(dateText(day), day)),
    );
    picker.value = data.day;
    const range = $("insights-range");
    if (!dates.length) {
      range.textContent = "Your reports and reviewed results will appear here.";
      const empty = make("section", null, "surface ip-empty");
      const start = make("button", "Back to library", "primary");
      start.onclick = () => library().catch(report);
      empty.append(
        make("h2", "Save your first practice report"),
        make(
          "p",
          "Choose Review for a daily PDF before starting an interview. After the session, check your times and save the report.",
        ),
        start,
      );
      body.replaceChildren(empty);
      return;
    }
    range.textContent =
      dateText(data.trend[0].day) +
      " – " +
      dateText(data.day) +
      " · " +
      data.timezone;
    const grid = make("div", null, "ip-grid");
    let reports = pdfList(data);
    let selected = data.day;
    async function selectDay(day) {
      if (selected === day) return;
      selected = day;
      releasePreviews();
      reports.textContent = "Checking saved PDFs…";
      const current = ++generation;
      try {
        const other =
          day === data.day ? data : await request("insights", { day });
        if (current !== generation) return;
        const section = pdfList(other);
        reports.replaceWith(section);
        reports = section;
      } catch (error) {
        if (current !== generation) return;
        selected = null;
        reports.textContent = "Select the date again to retry.";
        report(error);
      }
    }
    grid.append(chart(data.trend, selectDay), reports, reviews(data));
    body.replaceChildren(totals(data.trend), grid);
  }

  async function load(day) {
    close();
    const current = generation;
    body.textContent = "Reading local practice history…";
    try {
      const data = await request("insights", day ? { day } : {});
      if (current === generation) render(data);
    } catch (err) {
      if (current !== generation) return;
      body.replaceChildren();
      $("insights-range").textContent = "Local history unavailable.";
      report(err);
    }
  }

  picker.onchange = () => load(picker.value);
  $("insights-tab").onclick = () => {
    view("insights");
    $("insights-range").textContent = "";
    $("insights-picker").hidden = true;
    load();
  };
  return Object.freeze({ close });
})();
