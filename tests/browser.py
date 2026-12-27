"""Run the actual static mock and bundled audio in Chromium."""

import json
import shutil
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

# Decode and play every real clip to Chromium's silent output. A headless Mac
# can otherwise stall playback indefinitely while its hardware output is idle.
with sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=shutil.which("chromium")
        or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        headless=True,
        args=["--disable-audio-output"],
    )
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.add_init_script("""window.played=[]; const original = Audio;
    window.Audio=function(src){const a=new original(src);a.playbackRate=4;a.onended=null;
    a.addEventListener("ended",()=>played.push(src));return a};""")
    page.goto((Path(__file__).resolve().parents[1] / "mock/index.html").as_uri())
    if len(sys.argv) > 1:
        page.screenshot(path=sys.argv[1])
    page.click("#start")
    expect(page.locator("#line")).to_have_text("Listen to the question")
    page.check("#subtitles")
    expect(page.locator("#line")).to_contain_text("doubled")
    page.click("#replay")
    for i in range(3):
        expect(page.locator("#next")).to_be_visible(timeout=6000)
        page.click("#next")
    expect(page.locator("#line")).to_have_text("Interview complete")
    page.set_viewport_size({"width": 360, "height": 720})
    page.click("#demo")
    page.click("#reset")
    expect(page.locator("#line")).to_have_text("Mock interview")
    page.evaluate("played.length=0")
    page.click("#demo")
    expect(page.locator("#speaker")).to_have_text("SAMPLE CANDIDATE", timeout=6000)
    expect(page.locator("#line")).to_contain_text("Comparing traces")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    expect(page.locator("#line")).to_have_text("Interview complete", timeout=20000)
    assert page.evaluate("played") == [
        f"audio/{role}{n}.mp3" for n in range(1, 4) for role in "qa"
    ]
    page.evaluate(
        """window.Audio = function(){const a=document.createElement('audio');a.src='missing.mp3';return a;}"""
    )
    page.click("#start")
    expect(page.locator("#line")).to_have_text("Audio unavailable")
    page.click("#reset")
    assert not errors, errors
    browser.close()
    print(
        "Practice, replay, reset, subtitles, six audio tracks, mobile layout and failure handling passed"
    )

# Exercise the one-turn website using the real question clip and a test-only controller.
with sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=shutil.which("chromium")
        or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        headless=True,
        args=["--disable-audio-output"],
    )
    page = browser.new_page()
    root = Path(__file__).resolve().parents[1] / "mock"
    phase = "idle"
    mode = "short"
    advances = []
    starts = []
    shown = []
    played = []
    start_status = {"phase": "listening"}
    failure = None

    def handle(route):
        global phase
        name = route.request.url.split("/")[-1]
        if name == "profile.json":
            route.fulfill(json=json.loads((root / "questions.json").read_text())[0])
        elif name == "played":
            phase = "answer"
            route.fulfill(json={"phase": phase})
        elif name == "excerpt":
            route.fulfill(json={"highlight": "Reduced staged deployment time"})
        elif name == "advance":
            request = route.request
            advances.append(
                {
                    "method": request.method,
                    "header": request.headers.get("x-roleplay"),
                    "content_type": request.headers.get("content-type"),
                    "body": request.post_data_json,
                }
            )
            if len(advances) == 1:
                route.fulfill(
                    json={
                        "accepted": False,
                        "reason": "Add a short test for a missing old field, then try again.",
                        "phase": "listening",
                    }
                )
            else:
                route.fulfill(
                    json={"accepted": True, "reason": "", "phase": "listening"}
                )
        elif name == "start":
            starts.append(route.request.method)
            route.fulfill(json=start_status)
        elif name == "shown":
            shown.append(route.request.method)
            route.fulfill(json={"phase": phase, "mode": mode})
        elif name == "status":
            route.fulfill(
                json={
                    "phase": phase,
                    "mode": mode,
                    "seconds_left": 17,
                    "issue": failure,
                }
            )
        elif name.endswith(".mp3"):
            played.append(name)
            route.fulfill(
                path=root / "audio" / ("short" if name[0].isdigit() else "") / name,
                content_type="audio/mpeg",
            )
        else:
            route.fulfill(path=root / (name or "mic.html"))

    page.route("http://127.0.0.1:19999/**", handle)
    page.goto("http://127.0.0.1:19999/")
    page.click("#begin", timeout=4000)
    expect(page.locator("#line")).to_contain_text("precision measure")
    expect(page.locator("#speaker")).to_contain_text("SPEAK NOW", timeout=6500)
    expect(page.locator("#line")).to_contain_text("predicted positives")
    expect(page.locator("#begin")).to_be_disabled()
    assert starts == ["POST"]
    expect(page.locator("#state")).to_have_text("RECORDING · 17 s")
    phase = "saving"
    expect(page.locator("#state")).to_have_text("SAVING")
    expect(page.locator("#line")).to_contain_text("transcript and video")
    expect(page.locator("#speaker")).to_have_text("FINISHING RECORDING")
    phase = "captured"
    expect(page.locator("#state")).to_have_text("PENDING")
    page.reload()
    expect(page.locator("#state")).to_have_text("PENDING")
    with page.expect_response("**/shown"):
        phase = "passed"
        expect(page.locator("#state")).to_have_text("PASSED")
    with page.expect_response("**/shown"):
        page.reload()
        expect(page.locator("#state")).to_have_text("PASSED")
    assert shown == ["POST", "POST"]
    assert starts == ["POST"]
    expect(page.locator("#begin")).to_be_hidden()
    expect(page.locator("#answer-box")).to_be_hidden()
    assert played == ["001.mp3"]
    assert page.locator("#demo").count() == 0

    mode = "longer"
    phase = "idle"
    page.add_init_script(
        """const nativeAudio=Audio; window.Audio=function(src){const a=new nativeAudio(src);a.playbackRate=4;return a;}"""
    )
    page.reload()
    expect(page.locator("#line")).to_have_text("Backend engineer")
    expect(page.locator("#highlight")).to_contain_text("staged deployment")
    expect(page.locator("#answer-box")).to_be_hidden()
    page.click("#begin")
    expect(page.locator("#line")).to_have_text(
        "At Northwind, a database change could break older clients. Write a Python check that all the old fields still exist. How would you test it?"
    )
    expect(page.locator("#given")).to_contain_text("old_fields = {'id', 'name'}")
    expect(page.locator("#highlight")).to_be_hidden()
    expect(page.locator("#speaker")).to_contain_text("SPEAK NOW")
    expect(page.locator("#answer-box")).to_be_visible()
    expect(page.locator("#solution")).to_be_editable()
    page.click("#begin")
    expect(page.locator("#hint")).to_contain_text("Enter your Python answer")
    assert advances == []
    page.locator("#solution").fill("result = old_fields <= new_fields")
    page.click("#begin")
    expect(page.locator("#hint")).to_contain_text("Add a short test")
    assert advances == [
        {
            "method": "POST",
            "header": "mic",
            "content_type": "application/json",
            "body": {"turn": 0, "solution": "result = old_fields <= new_fields"},
        }
    ]
    page.click("#begin")
    expect(page.locator("#line")).to_have_text(
        "Now change the check to count missing fields. In the résumé example on screen, what did you own, and how did you measure the result?"
    )
    expect(page.locator("#highlight")).to_be_visible()
    expect(page.locator("#solution")).to_have_value("result = old_fields <= new_fields")
    expect(page.locator("#speaker")).to_contain_text("SPEAK NOW")
    expect(page.locator("#begin")).to_have_text("Finish")
    page.click("#begin")
    expect(page.locator("#hint")).to_contain_text("Change the code meaningfully")
    assert len(advances) == 2
    page.locator("#solution").fill("result = len(old_fields - new_fields)")
    page.set_viewport_size({"width": 360, "height": 720})
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    expect(page.locator("#solution")).to_be_visible()
    page.click("#begin")
    assert advances[-1] == {
        "method": "POST",
        "header": "mic",
        "content_type": "application/json",
        "body": {"turn": 1, "solution": "result = len(old_fields - new_fields)"},
    }
    phase = "captured"
    expect(page.locator("#state")).to_have_text("PENDING")
    with page.expect_response("**/shown"):
        phase = "passed"
        expect(page.locator("#line")).to_have_text("Practice delivered")
    assert played == ["001.mp3", "vacancy.mp3", "resume.mp3"]
    assert starts == ["POST", "POST"]

    start_status = {"phase": "failed", "issue": "mic"}
    for mode in ("short", "longer"):
        phase = "idle"
        page.reload()
        page.click("#begin")
        expect(page.locator("#line")).to_have_text("No live microphone signal")
        expect(page.locator("#state")).to_have_text("NOT PASSED")
        expect(page.locator("#hint")).to_contain_text("reopen")
        expect(page.locator("#begin")).to_be_hidden()
        expect(page.locator("#highlight")).to_be_hidden()
    assert played == ["001.mp3", "vacancy.mp3", "resume.mp3"]
    assert starts == ["POST"] * 4
    mode, phase, failure = "short", "failed", "reply"
    page.reload()
    expect(page.locator("#line")).to_contain_text("confirm the spoken line")
    expect(page.locator("#hint")).to_contain_text("final transcript")
    assert starts == ["POST"] * 4
    print(
        "One-turn mic check and two-turn résumé practice passed, including delivery and result recovery"
    )
    browser.close()
