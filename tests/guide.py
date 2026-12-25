"""Capture product states with fictional data on an isolated Actions runner."""

import argparse
import base64
import math
import shutil
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from panel import fixture
from scripts.questions import BANK, response


def save(page, target, name):
    page.evaluate("document.fonts.ready")
    page.wait_for_timeout(90)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if name in {"vacancy", "resume"}:
        expect(page.locator("#begin")).to_be_in_viewport(ratio=1)
        expect(page.locator("#solution")).to_be_in_viewport(ratio=1)
    page.screenshot(path=str(target / (name + ".png")), animations="disabled")
    print(name, flush=True)


def website(browser, target=None):
    page = browser.new_page(viewport={"width": 1272, "height": 780}, timezone_id="UTC")
    root = ROOT / "mock"
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    phase = "idle"
    issue = None
    mode = "short"

    def handle(route):
        nonlocal phase
        name = route.request.url.split("/")[-1]
        if name == "profile.json":
            route.fulfill(json=BANK[0])
        elif name == "played":
            phase = "answer"
            route.fulfill(json={"phase": phase})
        elif name == "excerpt":
            route.fulfill(
                json={
                    "highlight": "Tested rollback compatibility against PostgreSQL snapshots"
                }
            )
        elif name == "advance":
            route.fulfill(json={"accepted": True, "phase": "listening"})
        elif name == "start":
            route.fulfill(json={"phase": "listening"})
        elif name in ("shown", "status"):
            route.fulfill(
                json={"phase": phase, "mode": mode, "issue": issue, "seconds_left": 18}
            )
        elif name.endswith(".mp3"):
            assert name in ("001.mp3", "vacancy.mp3", "resume.mp3")
            route.fulfill(
                path=root / "audio" / ("short" if name[0].isdigit() else "") / name,
                content_type="audio/mpeg",
            )
        else:
            assert name in ("", "mic.html", "style.css", "mic.js", "favicon.ico"), name
            if name == "favicon.ico":
                route.fulfill(status=204)
            else:
                route.fulfill(path=root / (name or "mic.html"))

    page.route("http://127.0.0.1:19999/**", handle)
    page.goto("http://127.0.0.1:19999/")
    expect(page.locator("#begin")).to_be_enabled()
    if target:
        save(page, target, "ready")
    page.click("#begin")
    expect(page.locator("#line")).to_contain_text("precision measure")
    if target:
        save(page, target, "question")
    stills = [page.screenshot(type="jpeg", quality=75)]
    expect(page.locator("#speaker")).to_contain_text("SPEAK NOW", timeout=14000)
    expect(page.locator("#state")).to_have_text("RECORDING · 18 s")
    stills.append(page.screenshot(type="jpeg", quality=75))
    if target:
        save(page, target, "speak")
        for phase in ["saving", "captured", "passed"]:
            expect(page.locator("#state")).to_have_text(
                "PENDING" if phase == "captured" else phase.upper()
            )
            save(page, target, phase)
        phase = "failed"
        for issue, label, message in [
            ("mic", "mic-missing", "No live microphone signal"),
            ("reply", "reply-unmatched", "confirm the spoken line"),
            ("permissions", None, "Recording permission needed"),
            ("connection", None, "Strix captions unavailable"),
        ]:
            page.reload()
            expect(page.locator("#state")).to_have_text("NOT PASSED")
            expect(page.locator("#line")).to_contain_text(message)
            if label:
                save(page, target, label)
        issue = None
        mode = "longer"
        phase = "idle"
        page.reload()
        expect(page.locator("#line")).to_contain_text("Backend engineer")
        save(page, target, "longer")
        for index, (label, term) in enumerate(
            [("vacancy", "all the old fields still exist"), ("resume", "résumé")]
        ):
            page.click("#begin")
            expect(page.locator("#line")).to_contain_text(term)
            expect(page.locator("#speaker")).to_contain_text("SPEAK NOW", timeout=22000)
            expect(page.locator("#solution")).to_be_visible()
            page.locator("#solution").fill(
                "result = old_fields <= new_fields"
                if index == 0
                else "result = len(old_fields - new_fields)"
            )
            save(page, target, label)
        phase = "passed"
        page.click("#begin")
        expect(page.locator("#line")).to_have_text("Practice delivered")
        save(page, target, "delivered")
    assert not errors, errors
    page.close()
    return stills


def desk(browser, target):
    stills = website(browser)
    page = browser.new_page(viewport={"width": 1920, "height": 1045}, timezone_id="UTC")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto((ROOT / "panel/index.html").as_uri())
    page.wait_for_function("typeof window.renderDesk==='function'")
    now = 1798106400
    page.clock.set_fixed_time(now)
    assert page.evaluate("Date.now()") == now * 1000
    state = fixture()
    candidate = state["profile"]["candidate"]
    state.update(
        session="guide",
        started=now - 112,
        question_at="",
        recent=[],
        response={},
        activity={},
        presence={"codex": [now]},
        problem={"number": 1, "questions": 0, "can_reset": False},
    )
    state["profile"].update(mode="short", question_id="001")
    state["audio"] = {"at": now, "state": "Listening"}
    state["network"].update(
        at=now, start=now - 112, rtt_ms=7, packets=1400, bps=64300, size=7200000
    )

    def render(name):
        stats = page.evaluate("s=>renderDesk(s)", state)
        expected = {
            "connected": "Ready for question",
            "waiting": "Waiting for Codex",
            "streaming": "Streaming from Codex",
            "formula": "Mock answer",
            "reading": "Mock answer",
            "preview": "Mock answer",
            "code": "Response ready",
            "followup": "Follow-up",
            "reset": "Ready for question",
        }
        expect(page.locator("#phase")).to_contain_text(
            expected.get(name, "Recording stopped")
        )
        if name == "reading":
            assert (stats["spoken_words"], stats["partial_words"]) == (4, 2)
            assert page.evaluate('CSS.highlights.get("up-next").size') == 1
        if name == "streaming":
            expect(page.locator("#link")).to_contain_text("HTTPS 7 ms")
        expect(page.locator(".katex-error")).to_have_count(0)
        save(page, target, name)

    # Populate sparklines with a deterministic synthetic series.
    for n in range(60):
        state["processes"] = {"at": now - 60 + n}
        for i, (component, cpu, ram) in enumerate(
            [
                ("service", 1.2, 45000),
                ("speech", 32, 1210000),
                ("panel", 4, 309000),
                ("recorder", 9, 117000),
            ]
        ):
            value = {
                "cpu": round(
                    cpu
                    * (1 + 0.23 * math.sin(n / (i + 2)) + 0.12 * math.sin(1.73 * n)),
                    1,
                ),
                "rss": round(ram * (1 + 0.02 * math.cos(n * 0.21) + 0.0007 * n)),
            }
            if component == "recorder":
                state["network"].update(mac_cpu=value["cpu"] * 10, mac_rss=value["rss"])
            else:
                state["processes"][component] = value
        page.evaluate("s=>renderDesk(s)", state)
    render("connected")

    def prompt(item):
        state["recent"] += [
            {
                "at": now - 3,
                "role": "INTERVIEWER",
                "source": 0,
                "text": item["question"],
                "ms": 138,
            }
        ]
        state.update(
            question_at=str(now - 3),
            problem={"number": 1, "questions": 1, "can_reset": True},
        )

    prompt(BANK[0])
    render("waiting")
    state["response"] = {
        "phase": "streaming",
        "first": now - 2,
        "first_chars": 20,
        "at": now - 1,
        "text": BANK[0]["prose"],
    }
    render("streaming")
    state["response"].update(phase="ready", origin="mock", text=response(BANK[0]))
    render("formula")
    state["spoken"] = "Precision is the share"
    state["partial"] = {"text": "of predicted", "ms": 88}
    render("reading")
    for i, still in enumerate(stills, 1):
        page.evaluate(
            "s=>addPreview(s)",
            {
                "session": "guide",
                "number": i,
                "at": now - 3 + i,
                "src": "data:image/jpeg;base64," + base64.b64encode(still).decode(),
            },
        )
    state["activity"]["screenshot"] = {
        "phase": "done",
        "start": now - 1,
        "at": now,
        "size": len(stills[-1]),
        "count": 2,
    }
    state["activity"]["screen"] = {"phase": "busy", "start": now - 0.3, "at": now}
    render("preview")
    page.click("#thumb")
    page.click("#back")
    save(page, target, "gallery")
    page.keyboard.press("Escape")
    page.click("#profile")
    expect(page.locator("#details")).to_contain_text("sam.lee@example.org")
    save(page, target, "context")
    page.click("#dismiss")
    state.update(spoken="", partial={}, activity={}, recent=[])
    prompt(BANK[16])
    state["response"].update(text=response(BANK[16]), origin="codex")
    render("code")
    state["response"]["phase"] = "retained"
    state["question_at"] = str(now - 1)
    state["recent"] += [
        {
            "at": now - 2,
            "role": "YOU",
            "source": 1,
            "text": "The set intersection returns identifier three.",
        },
        {
            "at": now - 1,
            "role": "INTERVIEWER",
            "source": 0,
            "text": "And if one set is much larger?",
        },
    ]
    state["problem"]["questions"] = 2
    render("followup")
    state.update(
        response={},
        question_at="",
        recent=[],
        problem={"number": 2, "questions": 0, "can_reset": False},
    )
    render("reset")
    state["status"] = "Session ended"
    state["stopped"] = now - 1
    state["network"].update(end=now - 1)
    state["presence"] = {"upload": [now]}
    for job in ("encode", "review", "drive", "slack"):
        state["activity"] = {
            job: {
                "phase": "busy",
                "at": now - 1,
                "start": now - 2.6,
                "size": 3200000 if job in ("drive", "encode") else 0,
            }
        }
        render(job)
    state.update(activity={}, presence={})
    turns = [
        {"role": "INTERVIEWER", "at": now - 20, "text": BANK[0]["question"]},
        {"role": "ANSWER", "at": now - 19, "text": response(BANK[0])},
        {"role": "YOU", "at": now - 12, "text": BANK[0]["answer"]},
    ]
    record = {
        "session": "guide",
        "started": now - 112,
        "ended": now - 1,
        "name": candidate["name"],
        "title": candidate["title"],
        "mode": "short",
        "profile": state["profile"],
        "turns": turns,
    }
    page.expose_function(
        "readArchive",
        lambda action, _arg: (
            {"items": [record], "more": False} if action == "list" else record
        ),
    )
    render("stopped")
    page.click("#past")
    expect(page.locator(".record")).to_have_count(1)
    save(page, target, "history")
    page.click(".record")
    page.click("#next-turn")
    expect(page.locator("#phase")).to_contain_text("History")
    save(page, target, "replay")
    assert not errors, errors
    page.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("side", choices=["mac", "strix"])
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        path = (
            shutil.which("chromium")
            or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        )
        browser = pw.chromium.launch(
            executable_path=path if Path(path).is_file() else None,
            headless=True,
            args=["--mute-audio"],
        )
        try:
            (website if args.side == "mac" else desk)(browser, args.out)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
