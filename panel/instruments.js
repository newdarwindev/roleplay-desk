"use strict";

// All measurements originate on the private controller or its current Mac relay.
(() => {
  const get = (id) => document.getElementById(id);
  const jobs = {
    screenshot: ["Camera", "Fetching screenshot", "Screenshot fetched"],
    screen: ["ScanText", "Reading screen", "Screen read"],
    resume: ["ContactRound", "Reading résumé", "Résumé read"],
    context: ["FileSearch", "Fetching context", "Context fetched"],
    encode: ["Clapperboard", "Encoding", "Encoded"],
    review: ["Eye", "Reviewing", "Reviewed"],
    drive: ["CloudUpload", "Uploading to Drive", "Drive verified"],
    slack: ["MessageSquareShare", "Posting to Slack", "Slack verified"],
    response: ["Send", "Sending answer", "Answer sent"],
  };
  function unit(n) {
    if (n == null) return "—";
    const units = ["B", "KiB", "MiB", "GiB", "TiB"];
    let i = 0;
    while (n >= 1024 && i < units.length - 1) {
      n /= 1024;
      i++;
    }
    return (n < 10 && i > 0 ? n.toFixed(1) : Math.round(n)) + " " + units[i];
  }
  function seconds(n) {
    return n < 1
      ? Math.max(0, Math.round(1000 * n)) + " ms"
      : Math.max(0, n).toFixed(n < 60 ? 1 : 0) + " s";
  }
  function timer(n) {
    const t = Math.max(0, Math.floor(n));
    const parts = [Math.floor(t / 60) % 60, t % 60];
    if (t >= 3600) parts.unshift(Math.floor(t / 3600));
    return parts.map((x) => String(x).padStart(2, "0")).join(":");
  }
  function label(el, icon, value, title) {
    if (el.dataset.icon !== icon) {
      el.replaceChildren(glyph(icon), document.createElement("span"));
      el.dataset.icon = icon;
    }
    if (el.lastChild.textContent !== value) el.lastChild.textContent = value;
    el.hidden = !value;
    el.title = title || value;
  }
  function clients(s, now) {
    const connected = s.presence || {};
    const live = !!s.session && !s.stopped && !s.network?.end;
    const mac = live && now - s.network?.at < 5 ? 1 : 0;
    const count = (role) =>
      (connected[role] || []).filter((t) => now - t < 9).length;
    const specs = [
      ["mac", "Laptop", "Mac", mac],
      ["codex", "Bot", "Codex", count("codex")],
      ["upload", "CloudUpload", "Upload", count("upload")],
    ];
    for (const [id, icon, title, total] of specs) {
      let badge = get("client-" + id);
      if (!badge) {
        badge = document.createElement("span");
        badge.id = "client-" + id;
        badge.append(
          glyph(icon),
          document.createElement("span"),
          document.createElement("b"),
        );
        get("clients").append(badge);
      }
      badge.children[1].textContent = title;
      badge.lastElementChild.textContent = total;
      badge.classList.toggle("online", total > 0);
      badge.title =
        total +
        " connected " +
        title +
        " " +
        (total === 1 ? "client" : "clients") +
        (id === "mac" ? " · live HTTPS stream" : " · heartbeat within 9 s");
      badge.setAttribute("aria-label", badge.title);
    }
  }

  function activities(s, now) {
    const box = get("activity");
    const active = new Set();
    for (const [job, event] of Object.entries(s.activity || {})) {
      if (!Object.hasOwn(jobs, job)) continue;
      const [icon, busy, done] = jobs[job];
      const age = now - event.at;
      const recent = ["drive", "slack"].includes(job)
        ? 300
        : ["context", "response"].includes(job)
          ? 2
          : 9;
      if (event.phase === "done" && age > recent) continue;
      active.add(job);
      const phase =
        event.phase === "busy" && age > 120 ? "waiting" : event.phase;
      const duration =
        (event.phase === "busy" ? now : event.at) - (event.start || event.at);
      const text =
        phase === "error"
          ? job + " failed"
          : phase === "waiting"
            ? job + " pending"
            : phase === "done"
              ? done
              : busy;
      const value = [
        text,
        event.size ? unit(event.size) : "",
        duration > 0 ? seconds(duration) : "",
      ]
        .filter(Boolean)
        .join(" · ");
      let item = get("job-" + job);
      if (!item) {
        item = document.createElement("span");
        item.id = "job-" + job;
        box.append(item);
      }
      item.dataset.light = phase;
      const compact = ["context", "response"].includes(job) && phase === "done";
      const count = event.count ? "×" + event.count : "";
      label(item, icon, compact ? count || "✓" : value, value + " " + count);
    }
    for (const item of [...box.children])
      if (!active.has(item.id.slice(4))) item.remove();
  }

  const components = {
    recorder: ["Monitor", "Mac", "Mac recorder and relay"],
    service: ["Server", "API", "Strix HTTPS controller"],
    speech: ["AudioLines", "STT", "Strix speech recognizer"],
    panel: ["MonitorCog", "UI", "Strix display and its browser processes"],
  };
  let lastRead = 0;
  let timeline = {};
  function sparkline(canvas, values, metric) {
    const ctx = canvas.getContext("2d");
    const { width: w, height: h } = canvas;
    ctx.clearRect(0, 0, w, h);
    const ceiling = Math.max(metric === "cpu" ? 10 : 1024, ...values) * 1.12;
    const stroke = metric === "cpu" ? "#7dabb9" : "#928fba";
    ctx.fillStyle = "#1e3340";
    ctx.fillRect(0, h - 1, w, 1);
    ctx.beginPath();
    for (let j = 0; j < values.length; j++) {
      const x = ((60 - values.length + j) * w) / 59;
      const y = h - 2 - (values[j] / ceiling) * (h - 4);
      if (j === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.lineWidth = 2.2;
    ctx.strokeStyle = stroke;
    ctx.stroke();
    if (values.length) {
      ctx.lineTo(w, h);
      ctx.lineTo(((60 - values.length) * w) / 59, h);
      ctx.closePath();
      ctx.fillStyle = stroke + "35";
      ctx.fill();
    }
  }
  function loads(s) {
    const metrics = s.processes || {};
    const network = s.network || {};
    const key = metrics.at || network.at;
    if (!key || lastRead === key) return;
    lastRead = key;
    const parent = get("loads");
    for (const [name, [icon, short, long]] of Object.entries(components)) {
      const sample =
        name === "recorder" && network.mac_rss
          ? { cpu: network.mac_cpu / 10, rss: network.mac_rss }
          : metrics[name];
      let el = get("load-" + name);
      if (!sample && !el) continue;
      if (!el) {
        el = document.createElement("div");
        el.className = "load";
        el.id = "load-" + name;
        const head = document.createElement("span");
        head.append(glyph(icon), short);
        el.append(head);
        timeline[name] = { cpu: [], rss: [] };
        for (const metric of ["cpu", "rss"]) {
          const line = document.createElement("div");
          const graph = document.createElement("canvas");
          graph.width = 118;
          graph.height = 26;
          line.append(
            glyph(metric === "cpu" ? "Cpu" : "MemoryStick"),
            graph,
            document.createElement("span"),
          );
          el.append(line);
        }
        parent.append(el);
      }
      const last = !sample || (name === "recorder" && network.end);
      el.classList.toggle("frozen", !!last);
      if (!sample) continue;
      const detail = [
        long + (last ? " · Last sample" : ""),
        "Last 60 samples · one core = 100%",
      ];
      for (const [i, metric] of ["cpu", "rss"].entries()) {
        const value = sample[metric];
        const line = el.children[i + 1];
        const values = timeline[name][metric];
        if (!last && value != null) {
          values.push(value);
          if (values.length > 60) values.shift();
        }
        const format = (x) =>
          metric === "rss" ? unit(x * 1024) : x.toFixed(x < 10 ? 1 : 0) + "%";
        line.lastChild.textContent = value == null ? "—" : format(value);
        if (values.length) {
          sparkline(line.querySelector("canvas"), values, metric);
          detail.push(
            metric.toUpperCase() + " peak " + format(Math.max(...values)),
          );
        }
      }
      el.title = detail.join("\n");
      el.setAttribute(
        "aria-label",
        detail[0] +
          " · CPU " +
          el.children[1].textContent +
          " · RSS " +
          el.children[2].textContent,
      );
    }
  }

  const shots = [];
  let index = -1;
  const thumb = get("thumb"),
    gallery = get("gallery");
  function view(n) {
    index = Math.max(0, Math.min(shots.length - 1, n));
    const shot = shots[index];
    if (!shot) return;
    get("still").src = shot.src;
    get("position").textContent =
      "#" +
      shot.number +
      " · " +
      (index + 1) +
      " / " +
      shots.length +
      " · " +
      new Date(shot.at * 1000).toLocaleTimeString("en-GB");
    get("back").disabled = index === 0;
    get("next").disabled = index === shots.length - 1;
  }
  function clearShots() {
    if (gallery.open) gallery.close();
    thumb.hidden = true;
    thumb.firstElementChild.removeAttribute("src");
    get("still").removeAttribute("src");
    shots.length = 0;
    index = -1;
  }
  thumb.onclick = () => {
    view(shots.length - 1);
    gallery.showModal();
  };
  get("back").onclick = () => view(index - 1);
  get("next").onclick = () => view(index + 1);
  get("close").onclick = () => gallery.close();
  gallery.addEventListener("keydown", (e) => {
    if (e.key === "ArrowRight") view(index + 1);
    if (e.key === "ArrowLeft") view(index - 1);
  });
  let session = "";
  window.addPreview = (shot) => {
    if (
      shot.session !== session ||
      !shot.src.startsWith("data:image/jpeg;base64,") ||
      shot.number <= (shots.at(-1)?.number || 0)
    )
      return;
    shots.push(shot);
    if (shots.length > 60) {
      shots.shift();
      if (gallery.open) view(index - 1);
    }
    thumb.firstElementChild.src = shot.src;
    thumb.lastElementChild.textContent = shot.number;
    thumb.title = shots.length + " requested screenshots · Click to browse";
    thumb.hidden = false;
  };

  let counted = null;
  let tokenCount = 0;
  window.measureDesk = (s, soundText, stale) => {
    if (s.session !== session) {
      session = s.session;
      clearShots();
      get("loads").replaceChildren();
      timeline = {};
      lastRead = 0;
    }
    const now = Date.now() / 1000;
    const net = s.network || {};
    const r = s.response || {};
    const start = net.start || s.started;
    if (s.status === "Session ended" && shots.length) clearShots();
    const elapsed = (net.end || s.stopped || now) - start;
    label(
      get("clock"),
      "Clock3",
      start ? timer(elapsed) : "",
      "Session duration · " +
        (start ? new Date(start * 1000).toLocaleTimeString("en-GB") : ""),
    );
    if (counted !== r.text) {
      counted = r.text;
      tokenCount = 0;
      if (counted) {
        try {
          tokenCount = window.answerTokens(counted);
        } catch {
          /* optional estimate */
        }
      }
    }
    const words = r.text?.trim().split(/\s+/).length;
    label(
      get("tokens"),
      "Blocks",
      tokenCount ? "≈" + tokenCount + " tok" : words ? words + " words" : "",
      "Visible answer · o200k_base estimate · " +
        (words || 0) +
        " words · " +
        (r.text?.length || 0) +
        " characters",
    );
    const first = r.first - Number(s.question_at?.split("~")[0]);
    const span = r.at - r.first;
    const rate =
      span >= 0.1 && r.text.length > r.first_chars
        ? (r.text.length - r.first_chars) / span
        : 0;
    const performance =
      r.first && s.question_at
        ? seconds(first) + (rate ? " · " + Math.round(rate) + " ch/s" : "")
        : "";
    label(
      get("speed"),
      "Zap",
      performance,
      "First answer after caption · received characters per second · " +
        (r.updates || 0) +
        " updates",
    );
    const online = s.status.startsWith("Listening");
    const http = get("link");
    const lag = net.rtt_ms == null ? "" : " " + net.rtt_ms + " ms";
    const queued = net.backlog >= 32000;
    const transfer = net.dropped
      ? "⚠ " + net.dropped + " dropped"
      : queued
        ? "↑ " + unit(net.backlog) + " waiting"
        : net.bps != null
          ? unit(net.bps) + "/s"
          : "";
    const activity = net.dropped || queued
      ? transfer + (stale ? " · stalled" : lag ? " ·" + lag : "")
      : (stale ? "Link stalled" : "HTTPS" + lag) +
        (transfer ? " · " + transfer : "");
    const packed =
      net.pcm_size > 0 && net.size != null
        ? " of " +
          unit(net.pcm_size) +
          " framed audio · " +
          (100 * (1 - net.size / net.pcm_size)).toFixed(1) +
          "% saved"
        : "";
    const pending =
      net.backlog != null ? " · " + unit(net.backlog) + " waiting on Mac" : "";
    label(
      http,
      "Network",
      online ? activity : "",
      "Previous audio round trip" +
        lag +
        " · " +
        unit(net.size) +
        " sent" +
        packed +
        pending +
        " · " +
        (net.packets || 0) +
        " requests · " +
        (net.queue || 0) +
        " queued on Strix · " +
        (net.retries || 0) +
        " retries · " +
        (net.dropped || 0) +
        " dropped",
    );
    const ms =
      s.partial?.ms ?? s.recent.findLast((row) => Number.isFinite(row.ms))?.ms;
    const full =
      online && ms != null ? soundText + " · " + ms + " ms" : soundText;
    const reduced = soundText
      .replace("Transcribing browser audio", "Browser → text")
      .replace("Transcribing mic", "Mic → text")
      .replace("Interviewer speaking", "Interviewer")
      .replace("Mic speech detected", "Mic speaking")
      .replace("Loading speech recognition", "Loading speech");
    label(
      get("sound"),
      soundText.toLowerCase().includes("mic")
        ? "Mic"
        : soundText.startsWith("Transcribing")
          ? "Captions"
          : "AudioLines",
      reduced,
      full,
    );
    const decode = get("decode");
    decode.textContent = online && ms != null ? ms + " ms" : "";
    decode.title = "Last speech recognition time";
    clients(s, now);
    activities(s, now);
    loads(s);
  };
})();
