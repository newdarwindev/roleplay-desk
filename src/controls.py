"""Bridge the active Mac to the examples actually rendered by the local display.

Control messages carry no program, shell arguments, clipboard or text-field data.
Only the display owns the runner and the per-take grant. The media worker never
waits on the GUI or on an example process.
"""

import fcntl
import hashlib
import json
import re
import time
from functools import lru_cache
from pathlib import Path

if __package__:
    from . import telemetry
else:
    import telemetry

MAX_AGE = 3


@lru_cache(maxsize=1)
def presets():
    path = Path(__file__).resolve().parents[1] / "mock/questions.json"
    return {
        row["detail"].split("\n", 1)[1][:-3]
        for row in json.loads(path.read_text())
        if row["detail"].startswith("```python ") and row["detail"].endswith("\n```")
    }


def permitted(sample, enabled):
    # A preset is the exact reviewed Python body, regardless of any supplied
    # origin, language alias, profile or session name.
    return enabled or (sample["language"] == "python" and sample["code"] in presets())


def revision(state):
    values = [
        state["session"],
        state["problem"]["number"],
        state["question_at"],
        state["response"],
    ]
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def publish(state, samples, enabled, receipt):
    sid = state["session"]
    if not sid or state["status"] == "Session ended":
        return
    # The listener and display are separate processes. A late render must
    # never recreate transient data once the controller has retired a take.
    root = Path("sessions") / sid
    if not root.is_dir():
        return
    with (root / "view.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not (root / "processes.json").is_file():
            return
        directory = telemetry.preview_path(sid)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        telemetry.write(
            directory / "panel.json",
            {
                "revision": revision(state),
                "at": time.monotonic(),
                "examples": [
                    {
                        "language": item["language"],
                        "code": item["code"],
                        "allowed": permitted(item, enabled),
                    }
                    for item in samples
                ],
                "processes": state.get("processes", {}),
                "receipt": receipt,
            },
        )


def snapshot(state):
    path = telemetry.preview_path(state["session"]) / "panel.json"
    frame = telemetry.load(path)
    fresh = (
        frame.get("revision") == revision(state)
        and 0 <= time.monotonic() - frame["at"] < MAX_AGE
        and state["status"] != "Session ended"
    )
    if not fresh:
        return {**state, "examples": [], "revision": "", "receipt": {}}
    return {**state, **{k: v for k, v in frame.items() if k != "at"}}


def enqueue(state, command, received):
    if not isinstance(command, dict) or set(command) != {"id", "index", "revision"}:
        raise ValueError("Expected an example reference")
    nonce = command["id"]
    index = command["index"]
    if not isinstance(nonce, str) or not re.fullmatch("[a-f0-9]{32}", nonce):
        raise ValueError("Invalid request ID")
    if nonce in received:
        return {"queued": nonce}
    current = snapshot(state)
    if (
        not current["revision"]
        or current["revision"] != command["revision"]
        or type(index) is not int
        or not 0 <= index < len(current["examples"])
        or not current["examples"][index]["allowed"]
    ):
        raise ValueError("Example unavailable or Mac execution disabled")
    path = telemetry.preview_path(state["session"]) / "execute.json"
    now = time.monotonic()
    if now - telemetry.load(path).get("at", -MAX_AGE) < MAX_AGE or len(received) >= 500:
        raise ValueError("Execution busy or session limit reached")
    telemetry.write(path, {**command, "at": now})
    received.add(nonce)
    return {"queued": nonce}


def receive(state):
    if not state["session"] or state["status"] == "Session ended":
        return
    path = telemetry.preview_path(state["session"]) / "execute.json"
    command = telemetry.load(path)
    if command:
        path.unlink(missing_ok=True)
        if 0 <= time.monotonic() - command["at"] < MAX_AGE and command[
            "revision"
        ] == revision(state):
            return command
