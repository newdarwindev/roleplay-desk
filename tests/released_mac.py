"""Validate a released Roleplay Desk app from either Mac's system Python.

The default run checks the bundle, signature, assets and idle HTTPS service.
``--live`` additionally starts a synthetic session and sends only bundled audio.
It never uses the microphone or prints session data.
"""

import argparse
import json
import plistlib
import re
import secrets
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True

DEFAULT_RESOURCES = Path.home() / "Applications/Roleplay Desk.app/Contents/Resources"
EXPECTED_ID = "dev.newdarwin.RoleplayDesk"
EXPECTED_VERSION = "1.2.0"
PROMPT_ID = "017"


def fail(message):
    raise RuntimeError(message)


def verify_bundle(resources):
    resources = resources.expanduser().resolve()
    app = resources.parent.parent
    info_path = app / "Contents/Info.plist"
    if not info_path.is_file() or resources.name != "Resources":
        fail("app bundle layout")
    try:
        info = plistlib.loads(info_path.read_bytes())
        version = (resources / "VERSION").read_text().strip()
        revision = (resources / "REVISION").read_text().strip()
    except (OSError, ValueError, plistlib.InvalidFileException):
        fail("release metadata")
    if (
        info.get("CFBundleIdentifier") != EXPECTED_ID
        or info.get("CFBundleShortVersionString") != version
        or info.get("CFBundleVersion") != version
        or version != EXPECTED_VERSION
        or not re.fullmatch(r"\d+\.\d+\.\d+", version)
        or not re.fullmatch(r"[0-9a-f]{40}", revision)
        or info.get("LSUIElement") is not True
    ):
        fail("release metadata")
    for rel in (
        "panel/index.html",
        "panel/panel.js",
        "panel/answer-layout.js",
        "panel/panel.css",
        "panel/token-count.js",
        "panel/companion.js",
        "panel/shortcuts.js",
        "scripts/companion.py",
        "scripts/browser_link.py",
        "scripts/browser_trust.py",
        "src/web_assets.py",
        "src/practice_library.py",
        "scripts/practice.py",
        "scripts/practice_form.py",
        "scripts/practice_insights.py",
        "mock/practice/index.html",
        "mock/practice/ai-system-design.json",
        "src/steps.py",
        "mock/questions.json",
        "mock/audio/short/017.mp3",
        "scripts/client.py",
        "scripts/questions.py",
        "server.pem",
    ):
        item = resources / rel
        if not item.is_file() or item.stat().st_size == 0:
            fail("bundled assets")
    html = (resources / "panel/index.html").read_text()
    if 'src="panel.js"' not in html or 'href="panel.css"' not in html:
        fail("panel asset references")
    try:
        subprocess.run(
            ["/usr/bin/codesign", "--verify", "--strict", str(app)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        fail("code signature")
    return resources, version, revision


def load_client(resources):
    sys.path.insert(0, str(resources))
    from scripts.client import Client, Unavailable
    from scripts.questions import question, response

    return Client, Unavailable, question, response


def verify_idle(resources):
    Client, _, _, _ = load_client(resources)
    client = Client()
    try:
        status = client.request("health")
    except (OSError, RuntimeError, ValueError, KeyError):
        fail("trusted HTTPS health check")
    finally:
        client.http.close()
    if (
        status.get("transport") != "https"
        or status.get("busy") is not False
        or status.get("version") != EXPECTED_VERSION
    ):
        fail("trusted HTTPS service is not idle")
    return Client


def transcribe(client, item, audio_path):
    ffmpeg = shutil.which("ffmpeg") or (
        "/opt/homebrew/bin/ffmpeg"
        if Path("/opt/homebrew/bin/ffmpeg").is_file()
        else None
    )
    if not ffmpeg:
        fail("ffmpeg unavailable for live audio")
    try:
        pcm = subprocess.check_output(
            [
                ffmpeg,
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(audio_path),
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "s16le",
                "-",
            ],
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        fail("bundled audio decode")
    pcm += bytes(38400)
    rows = []
    for offset in range(0, len(pcm), 48000):
        block = pcm[offset : offset + 48000]
        rows.extend(client.audio(struct.pack("<BI", 0, len(block)) + block))
    deadline = time.monotonic() + 8
    settle = time.monotonic() + 0.35
    while time.monotonic() < deadline and (not rows or time.monotonic() < settle):
        time.sleep(0.05)
        found = client.audio(b"")
        if found:
            rows.extend(found)
            settle = time.monotonic() + 0.35
    return rows


def await_panel(client, predicate, timeout, message):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = client.request("panel")
        if predicate(state):
            return state
        time.sleep(0.12)
    fail(message)


def browser_request(Client, route, token="", status=200):
    from scripts.browser_link import ORIGIN

    if ORIGIN != "https://roleplay-desk.local:47652":
        fail("unexpected browser origin")
    # Use a fresh connection. No Authorization or native headers go to a page.
    connection = Client().http
    try:
        if token:
            connection.request(
                "POST",
                route,
                b"{}",
                {
                    "Origin": ORIGIN,
                    "Content-Type": "application/json",
                    "X-Desk-View": token,
                },
            )
        else:
            connection.request("GET", route)
        response = connection.getresponse()
        payload = response.read()
        if (
            response.status != status
            or response.getheader("Cache-Control") != "no-store"
        ):
            fail("Strix browser response")
        return json.loads(payload) if token else payload
    finally:
        connection.close()


def paired_view(client, Client, initial):
    for path, marker in [("/", b"companion.js"), ("/companion.js", b"/desk/")]:
        if marker not in browser_request(Client, path):
            fail("Strix browser assets")
    invite = client.request(
        "browser",
        {
            "owner": secrets.token_urlsafe(32),
            "action": "open",
            "keys": ["copy", "run"],
        },
    )["invitation"]
    tab = browser_request(Client, "/desk/claim", invite)["view"]
    browser_request(Client, "/desk/claim", invite, 410)
    panel = browser_request(Client, "/desk/view", tab)
    if (
        len({client.key, tab, invite}) != 3
        or not panel["companion"]
        or panel["session"] != initial["session"]
        or panel["revision"] != initial["revision"]
        or panel["examples"] != initial["examples"]
    ):
        fail("paired browser view")
    return tab


def live_check(resources, Client, Unavailable, match_question, response_for):
    bank = json.loads((resources / "mock/questions.json").read_text())
    item = next((row for row in bank if row["id"] == PROMPT_ID), None)
    if not item:
        fail("bundled prompt")
    client = Client()
    if client.request("health").get("busy") is not False:
        fail("service was busy before live check")
    session = "release-check-" + secrets.token_hex(8)
    started = False
    try:
        client.start(session)
        started = True
        if not client.audio_deflate:
            fail("Strix did not negotiate compressed audio")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            events = client.audio(b"")
            if any(row.get("text", "").startswith("Listening") for row in events):
                break
            time.sleep(0.1)
        else:
            fail("recognizer startup")
        # Larger than the uncompressed wire limit. Exercise the release pair.
        client.audio((struct.pack("<BI", 0, 32000) + bytes(32000)) * 5)
        events = transcribe(client, item, resources / "mock/audio/short/017.mp3")
        prompt = match_question(events, item)
        if not prompt or prompt.get("role") != "INTERVIEWER":
            fail("bundled question was not recognized on its expected channel")
        question_key = str(prompt["at"])
        client.answer(question_key, response_for(item), "ready", "mock")
        initial = await_panel(
            client,
            lambda state: (
                state.get("question_at") == question_key
                and state.get("response", {}).get("text") == response_for(item)
                and bool(state.get("revision"))
                and isinstance(state.get("examples"), list)
            ),
            8,
            "matching panel response",
        )
        expected = item["detail"].split("\n", 1)[1][:-3]
        index = next(
            (
                i
                for i, row in enumerate(initial["examples"])
                if row.get("language") == "python"
                and row.get("code") == expected
                and row.get("allowed") is True
            ),
            None,
        )
        if index is None:
            fail("preapproved Python example")
        tab = paired_view(client, Client, initial)
        request_id = secrets.token_hex(16)
        queued = client.request(
            "execute",
            {"id": request_id, "revision": initial["revision"], "index": index},
        )
        if queued.get("queued") != request_id:
            fail("example queue acknowledgement")
        await_panel(
            client,
            lambda state: (
                state.get("receipt") == {"id": request_id, "result": "Opened on Strix"}
            ),
            12,
            "example execution receipt",
        )
        client.request("reset", {"number": initial["problem"]["number"]})
        try:
            client.request(
                "execute",
                {
                    "id": secrets.token_hex(16),
                    "revision": initial["revision"],
                    "index": index,
                },
            )
        except Unavailable:
            pass
        else:
            fail("obsolete example revision was accepted")
    except Exception as exc:
        if isinstance(exc, RuntimeError):
            raise
        fail("synthetic live check")
    finally:
        if started:
            try:
                result = client.stop()
                if result.get("exit") != 0:
                    fail("synthetic session stop")
            except (OSError, RuntimeError, ValueError, KeyError):
                fail("synthetic session stop")
        client.http.close()
    browser_request(Client, "/desk/view", tab, 410)
    print(
        "Direct Strix HTTPS page, single-use invitation, same example and expiry verified."
    )
    if client.request("health").get("busy") is not False:
        fail("service did not return to idle")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--resources",
        type=Path,
        default=DEFAULT_RESOURCES,
        help="app Contents/Resources directory (defaults to the installed app)",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="send bundled prompt 017 to an idle Strix and exercise the panel",
    )
    args = parser.parse_args()
    resources, version, revision = verify_bundle(args.resources)
    Client = verify_idle(resources)
    print("Bundle signature, release metadata and panel assets: OK")
    print("Trusted HTTPS health check and idle state: OK")
    print("Version " + version + "; revision " + revision)
    if args.live:
        _, Unavailable, match_question, response_for = load_client(resources)
        live_check(resources, Client, Unavailable, match_question, response_for)
        print("Synthetic bundled-audio and panel exercise: OK; service idle")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        print("Roleplay Desk validation failed at: " + str(exc), file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError, KeyError, TypeError):
        print("Roleplay Desk validation failed.", file=sys.stderr)
        sys.exit(1)
