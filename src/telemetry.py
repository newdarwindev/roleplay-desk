"""Small local status records. No pictures, credentials or captured text in the metrics."""

import json
import os
import re
import time
from pathlib import Path

JOBS = {
    "screenshot",
    "screen",
    "resume",
    "context",
    "encode",
    "review",
    "drive",
    "slack",
    "response",
}
PHASES = {"busy", "done", "error"}


def write(path, data):
    temp = path.with_name(f".{path.name}-{os.getpid()}")
    temp.write_text(json.dumps(data))
    temp.replace(path)


def load(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def report(root, job, phase, size=0):
    if (
        job not in JOBS
        or phase not in PHASES
        or not isinstance(size, int)
        or not 0 <= size < 2**51
    ):
        raise ValueError("Invalid activity")
    file = root / "activity.json"
    jobs = load(file)
    prev = jobs.get(job, {})
    now = time.time()
    start = prev["start"] if prev.get("phase") == "busy" else now
    jobs[job] = {
        "phase": phase,
        "at": now,
        "start": start,
        "size": size or prev.get("size", 0) if start != now else size,
        "count": prev.get("count", 0) + (phase == "done"),
    }
    write(file, jobs)
    return jobs[job]


def recent_clients(root):
    cutoff = time.time() - 9
    return {
        key: seen for key, seen in load(root / "clients.json").items() if seen > cutoff
    }


def presence_summary(root):
    summary = {"codex": [], "upload": []}
    for key, seen in recent_clients(root).items():
        summary[key.split(":")[0]].append(seen)
    return summary


def presence(root, data):
    role, client, online = data["role"], data["client"], data["online"]
    if (
        role not in ("codex", "upload")
        or not re.fullmatch(r"[a-f0-9]{16}", client)
        or type(online) is not bool
    ):
        raise ValueError("Invalid client presence")
    active = recent_clients(root)
    key = role + ":" + client
    active.pop(key, None)
    if online:
        if len(active) >= 64:
            raise ValueError("Too many clients")
        active[key] = time.time()
    write(root / "clients.json", active)
    return {"online": online}


class Network:
    def __init__(self, directory, worker):
        self.file = directory / "network.json"
        self.start = time.time()
        self.worker = worker
        self.bytes = self.pcm_size = self.last_bytes = 0
        self.previous = self.start
        self.rate = 0
        self.last_write = 0
        self.state = {}
        self.update({}, 0, 0, 0)

    def update(self, headers, nbytes, number, pending, *, ended=False, pcm_size=None):
        at = time.time()
        self.bytes += nbytes
        self.pcm_size += nbytes if pcm_size is None else pcm_size
        if at - self.previous >= 1:
            self.rate = round((self.bytes - self.last_bytes) / (at - self.previous))
            self.last_bytes, self.previous = self.bytes, at

        def number_header(key):
            value = headers.get(key, "")
            return int(value) if value.isdigit() and len(value) <= 12 else None

        if headers:
            self.state.update(
                rtt_ms=number_header("X-Rtt-Ms"),
                mac_cpu=number_header("X-Cpu-Tenths"),
                mac_rss=number_header("X-Rss-Kib"),
                retries=number_header("X-Retries"),
                dropped=number_header("X-Dropped"),
                backlog=number_header("X-Backlog-Bytes"),
            )
        # Preserve the final queue reading, even when writes are throttled.
        if at - self.last_write < 0.4 and not ended:
            return
        self.state.update(
            at=at,
            start=self.start,
            end=at if ended else None,
            packets=number,
            size=self.bytes,
            pcm_size=self.pcm_size,
            bps=self.rate,
            queue=pending,
        )
        write(self.file, self.state)
        self.last_write = at


def read_process(pid, tree=False):
    """Linux RSS in KiB and cumulative CPU seconds. Only inspect this app's PIDs."""
    pending = [int(pid)]
    visited = set()
    ticks = pages = 0
    while pending:
        child = pending.pop()
        if child in visited:
            continue
        visited.add(child)
        base = Path("/proc") / str(child)
        try:
            fields = (base / "stat").read_text().rsplit(")", 1)[1].split()
            ticks += int(fields[11]) + int(fields[12])
            pages += int(fields[21])
            if tree:
                for path in (base / "task").glob("*/children"):
                    pending.extend(map(int, path.read_text().split()))
        except (ValueError, OSError, IndexError):
            continue
    return ticks / os.sysconf("SC_CLK_TCK"), pages * os.sysconf("SC_PAGE_SIZE") // 1024


class Processes:
    def __init__(self):
        self.previous = {}
        self.latest = {}
        self.last = 0

    def sample(self, root):
        now = time.monotonic()
        if now - self.last < 1:
            return self.latest
        self.last = now
        latest = {"at": time.time()}
        for name, pid in [
            ("panel", os.getpid()),
            *load(root / "processes.json").items(),
        ]:
            if name not in ("panel", "speech", "service"):
                continue
            cpu, rss = read_process(pid, tree=name == "panel")
            if not rss:
                continue
            old = self.previous.get(name)
            value = None
            if old and old[0] == pid:
                value = round(100 * max(0, cpu - old[1]) / (now - old[2]), 1)
            latest[name] = {"cpu": value, "rss": rss}
            self.previous[name] = (pid, cpu, now)
        self.latest = latest
        return latest


def preview_path(sid):
    # A session-specific directory on the user's runtime filesystem.
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    if not runtime.is_dir():
        import tempfile

        runtime = Path(tempfile.gettempdir())
    return runtime / f"roleplay-previews-{os.getuid()}-{sid}"


def clear_previews(sid):
    directory = preview_path(sid)
    if directory.is_dir() and not directory.is_symlink():
        for preview in directory.glob("*.jpg"):
            preview.unlink(missing_ok=True)
        for preview in directory.glob("*.part"):
            preview.unlink(missing_ok=True)
        for message in ("panel.json", "execute.json"):
            (directory / message).unlink(missing_ok=True)
        for message in directory.glob(".*.json-*"):
            message.unlink(missing_ok=True)
        directory.rmdir()
