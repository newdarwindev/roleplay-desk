"""Render every shipped answer and exercise widgets, scrolling and local actions."""

import base64
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.questions import BANK, response

BROWSER = (
    shutil.which("chromium")
    or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
)


def fixture():
    now = time.time()
    profile = json.loads((ROOT / "mock/profile.json").read_text())
    return {
        "session": "test",
        "status": "Listening · CUDA",
        "question_at": str(now - 1.5),
        "profile": profile,
        "audio": {"state": "Listening", "at": now},
        "recent": [
            {"role": "YOU", "text": "Example reply", "at": now - 5},
            {"role": "INTERVIEWER", "text": "A question?", "at": now - 1.5, "ms": 123},
        ],
        "response": {
            "text": "",
            "phase": "ready",
            "first": now - 0.6,
            "at": now,
            "first_chars": 15,
        },
        "activity": {"screenshot": {"phase": "busy", "at": now, "start": now - 0.2}},
        "processes": {
            "at": now,
            "speech": {"cpu": 25, "rss": 123000},
            "panel": {"cpu": 1.2, "rss": 77000},
            "service": {"cpu": 0.2, "rss": 20000},
        },
        "network": {
            "start": now - 91,
            "at": now,
            "rtt_ms": 7,
            "bps": 64302,
            "size": 127324,
            "packets": 100,
            "mac_cpu": 123,
            "mac_rss": 48000,
        },
    }


def test_panel():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=BROWSER, headless=True)
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        page.set_default_timeout(3500)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on(
            "request",
            lambda r: (
                errors.append(r.url) if r.url.startswith(("https:", "http:")) else None
            ),
        )
        page.goto((ROOT / "panel/index.html").as_uri())
        actions = []
        page.expose_function(
            "exampleAction", lambda *args: actions.append(args) or "Done"
        )
        state = fixture()

        def show():
            state["audio"]["at"] = time.time()
            return page.evaluate("s=>window.renderDesk(s)", state)

        show()
        page.evaluate("document.fonts.ready")
        for width, height in [(1920, 1080), (1280, 720), (768, 640)]:
            page.set_viewport_size({"width": width, "height": height})
            for item in BANK:
                state["recent"][-1]["text"] = item["question"]
                state["response"]["text"] = response(item)
                result = show()
                assert result["detail"] == (
                    "math" if item["detail"].startswith("$") else "code"
                ), item["id"]
                assert result["profile"]
                assert result["math"] and result["total_words"] >= 3, item["id"]
                if width == 1280:
                    rendered = page.evaluate(r"""()=> {
                      const lines=document.getElementById("spoken");
                      const visual=document.getElementById("visual");
                      const terms=[...lines.querySelectorAll("strong")].map(e=>getComputedStyle(e).color);
                      const formula=new Set([...visual.querySelectorAll(".katex-html *")].map(e=>getComputedStyle(e).color));
                      const speech=lines.innerText.replace(/^\s*[-*]\s+/gm, " ").replace(/\s+/g, " ").trim();
                      return {match:terms.length>=2 && terms.every(color=>formula.has(color)),italic:!!lines.querySelector("em"),
                        order: visual.getBoundingClientRect().bottom <= lines.getBoundingClientRect().top + 1, speech};
                    }""")
                    assert (
                        rendered["match"] and rendered["order"] and rendered["italic"]
                    ), (item["id"], rendered)
                    assert rendered["speech"] == item["answer"], (item["id"], rendered)
                    state["spoken"] = item["answer"]
                    tracked = show()
                    assert tracked["spoken_words"] == tracked["total_words"], (
                        item["id"],
                        tracked,
                    )
                    state["spoken"] = ""
                assert page.locator(".katex-error").count() == 0, item["id"]
                if result["detail"] == "code":
                    assert len(result["samples"]) == 1, (
                        width,
                        item["id"],
                        result,
                        page.locator("#phase").inner_text(),
                    )
                    assert page.locator("code.hljs span").count() > 0
                    assert page.evaluate("""() => {
                        const el=document.querySelector("code.hljs");
                        const marks=[...el.querySelectorAll("mark[data-concept]")];
                        return marks.length>=2 && marks.every(m=>{
                            const formula=document.querySelector('.katex-html [data-concept="'+m.dataset.concept+'"]');
                            return !!formula && m.title && getComputedStyle(m).backgroundColor===getComputedStyle(formula).backgroundColor;
                        });
                    }"""), item["id"]
                    assert (
                        page.locator("code.hljs").text_content()
                        == result["samples"][0]["code"]
                    ), item["id"]
                details = page.evaluate("""() => {
                  const a=document.querySelector('#answer');
                  return [innerHeight,a.clientHeight,a.clientWidth,a.scrollWidth,parseFloat(getComputedStyle(a).fontSize),a.scrollHeight,document.body.scrollHeight];
                }""")
                assert details[2] >= details[3] - 1 and details[0] >= details[6], (
                    width,
                    item["id"],
                    details,
                )
                if width >= 1280:
                    assert details[1] >= details[0] * 0.77 and details[4] >= 22, (
                        width,
                        item["id"],
                        details,
                    )
                if width == 1920 and item["id"] == "001":
                    assert details[4] >= 86
        page.set_viewport_size({"width": 1920, "height": 1080})
        state = fixture()
        state["response"]["text"] = response(BANK[16])
        show()
        expect(page.locator("#clock")).to_contain_text("01:3")
        link = page.locator("#link")
        expect(link).to_contain_text("7 ms")
        assert "waiting on Mac" not in link.get_attribute("title")
        state["network"].update(pcm_size=254648, backlog=196608)
        show()
        expect(link).to_contain_text("192 KiB waiting")
        assert "192 KiB waiting on Mac" in link.get_attribute("title")
        assert "50.0% saved" in link.get_attribute("title")
        state["network"].update(dropped=8)
        show()
        expect(link).to_contain_text("8 dropped")
        state["network"].update(backlog=0, dropped=0)
        show()
        expect(link).to_contain_text("KiB/s")
        expect(page.locator("#decode")).to_contain_text("123 ms")
        expect(page.locator(".rail strong")).to_have_text("Roleplay Desk")
        state["recent"] = state["recent"] * 3
        state["presence"] = {
            "codex": [time.time(), time.time() - 20],
            "upload": [time.time()],
        }
        show()
        expect(page.locator("#client-codex b")).to_have_text("1")
        expect(page.locator("#client-upload b")).to_have_text("1")
        expect(page.locator("#history .turn")).to_have_count(6)

        def positions():
            return page.evaluate(
                """() => ["clients","sound","decode","link","clock","phase","answer"].map(id=>{const r=document.getElementById(id).getBoundingClientRect();return [r.x,r.y,r.width,r.height]})"""
            )

        original = positions()
        for text in [
            "Transcribing browser audio",
            "Interviewer speaking",
            "Transcribing mic",
            "Listening",
        ]:
            state["audio"]["state"] = text
            show()
            assert positions() == original, (text, positions(), original)
        expect(page.locator("#tokens")).to_contain_text("tok")
        expect(page.locator("#job-screenshot")).to_contain_text("Fetching")
        expect(page.locator("#loads canvas")).to_have_count(8)
        page.click("#profile")
        expect(page.locator("#details")).to_contain_text("sam.lee@example.org")
        expect(page.locator("#details")).to_contain_text("2023-06")
        expect(page.locator("#details")).to_contain_text("Northwind")
        page.click("#dismiss")
        assert not actions

        def highlights(key):
            return page.evaluate(
                "key=>Array.from(CSS.highlights.get(key)||[],r=>r.toString())", key
            )

        assert highlights("spoken") == []
        state["partial"] = {"text": "The set"}
        assert show()["partial_words"] == 2
        assert highlights("interim") == ["The", "set"]
        assert highlights("up-next") == ["intersection"]
        state["partial"] = {"text": "unrelated words"}
        assert show()["partial_words"] == 0
        state["spoken"] = "The set intersection returns identifier three."
        state.pop("partial")
        assert show()["spoken_words"] == 6
        assert highlights("up-next") == ["Expected"]
        assert not page.evaluate(
            """()=>[...CSS.highlights.get("spoken")].some(range=>range.startContainer.parentElement.closest("pre,.katex"))"""
        )
        state["question_at"] = str(time.time())
        state["spoken"] = ""
        assert show()["spoken_words"] == 0
        assert highlights("up-next") == ["The"]
        page.click('[data-action="copy"]')
        page.click('[data-action="run"]')
        assert [a[0] for a in actions] == ["copy", "run"]
        jpg = base64.b64encode(
            page.screenshot(
                type="jpeg", clip={"x": 0, "y": 0, "width": 128, "height": 96}
            )
        ).decode()
        for n in range(1, 4):
            page.evaluate(
                "s=>window.addPreview(s)",
                {
                    "session": "test",
                    "number": n,
                    "at": time.time(),
                    "src": "data:image/jpeg;base64," + jpg,
                },
            )
        page.click("#thumb")
        page.click("#back")
        expect(page.locator("#position")).to_contain_text("2 / 3")
        page.keyboard.press("ArrowLeft")
        expect(page.locator("#position")).to_contain_text("1 / 3")
        page.keyboard.press("Escape")
        state["response"]["phase"] = "streaming"
        show()
        expect(page.locator('[data-action="run"]')).to_be_disabled()
        expect(page.locator("#phase")).to_contain_text("Streaming")
        state["response"]["text"] = "\n".join(["- Talk through the work."] * 48)
        show()

        def gap():
            return page.locator("#answer").evaluate(
                "(a)=>a.scrollHeight-a.clientHeight-a.scrollTop"
            )

        assert gap() < 2
        page.locator("#answer").evaluate("(a)=>a.scrollTop=40")
        expect(page.locator("#jump")).to_be_visible()
        state["response"]["text"] += "\n- One more."
        show()
        assert gap() > 100
        page.click("#jump")
        assert gap() < 2
        scrolls = page.evaluate(
            """()=>[...document.querySelectorAll("*")].filter(el=>["scroll","auto"].includes(getComputedStyle(el).overflowY)&&el.scrollHeight>el.clientHeight).map(el=>el.id)"""
        )
        assert scrolls == ["answer"], scrolls
        state["response"]["text"] = (
            '<img src="https://example.invalid/p.png" onerror="exampleAction()">\n\n$E=mc^2$'
        )
        state["response"]["phase"] = "ready"
        show()
        assert not page.locator("#answer img").count()
        assert page.locator("#answer .katex").count() == 1
        state["status"] = "Session ended"
        state["network"]["end"] = time.time()
        show()
        expect(page.locator("#thumb")).to_be_hidden()
        assert not page.locator("#still").get_attribute("src")
        assert len(actions) == 2
        assert not errors, errors
        browser.close()
        print(
            "100 answers at three window sizes, scrolling, activity, math, code, profile and thumbnails passed"
        )


def desktop_test():
    import tempfile

    from src import examples

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sample"
        for language, code in [
            ("python", "print(6*7)"),
            ("js", "console.log(6*7)"),
            ("sql", "select 6*7;"),
            ("bash", "echo $((6*7))"),
            ("c", '#include <stdio.h>\nint main(){printf("%d",6*7);}'),
            ("cpp", "#include <iostream>\nint main(){std::cout << 6*7;}"),
        ]:
            path.write_text(code)
            out = subprocess.run(
                examples.sandbox(language, path),
                text=True,
                capture_output=True,
                check=False,
                timeout=12,
            )
            assert out.returncode == 0 and out.stdout.strip() == "42", (language, out)
        for code, expected, status in [
            ("6 * 7", "42", 0),
            ("from __future__ import annotations\nx = 6 * 7", "x = 42", 0),
            ("def f():\n    print('once')\n    return 42\nf()", "once\n42", 0),
            ("if __name__ == '__main__':\n    print(42)", "42", 0),
            ("import numpy as np\nnp.arange(3).tolist()", "[0, 1, 2]", 0),
            ("from scipy.special import expit\nfloat(expit(0))", "0.5", 0),
            ("import pandas as pd\nint(pd.Series([40,2]).sum())", "42", 0),
            ("def score(x):\n    return x", "Defined score", 0),
            ("print(1 / 0)", "ZeroDivisionError", 1),
            ("def incomplete(", "SyntaxError", 1),
        ]:
            path.write_text(code)
            out = subprocess.run(
                examples.sandbox("py", path),
                check=False,
                text=True,
                capture_output=True,
                timeout=10,
            )
            assert out.returncode == status, (code, out)
            if status:
                assert (
                    expected in out.stderr
                    and "snippet.py" in out.stderr
                    and "harness.py" not in out.stderr
                ), out
            elif expected.startswith("Defined"):
                assert expected in out.stdout, out
            else:
                assert out.stdout.strip() == expected, (code, out)
        for item in BANK:
            if item["detail"].startswith("$"):
                continue
            path.write_text("\n".join(item["detail"].splitlines()[1:-1]))
            out = subprocess.run(
                examples.sandbox("python", path),
                text=True,
                capture_output=True,
                check=False,
                timeout=5,
            )
            assert out.returncode == 0 and out.stdout.strip(), (item["id"], out)
    print(
        "All six example runtimes and all twenty shipped programs passed in isolation"
    )


if __name__ == "__main__":
    test_panel()
    if "--desktop" in sys.argv:
        desktop_test()
