"""Inspect the unpacked release with the client Mac's system interpreter."""

import argparse
import hashlib
import json
import plistlib
import select
import subprocess
import sys
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit


def check_practice(resources):
    """Launch the packaged CLI with an empty home and no recorder or user data."""
    with TemporaryDirectory() as home:
        directory = Path(home) / "Library/Application Support/Roleplay Desk/Practice"
        directory.mkdir(mode=0o700, parents=True)
        existing = directory / "library.sqlite3"
        existing.write_bytes(b"unrelated catalog")
        command = [str(resources / "scripts/desk"), "practice"]
        env = {"PATH": "/usr/bin:/bin", "HOME": home, "CFFIXED_USER_HOME": home}
        with subprocess.Popen(
            command, cwd=home, env=env, stdout=subprocess.PIPE, text=True
        ) as process:
            try:
                assert select.select([process.stdout], [], [], 15)[0]
                url = urlsplit(process.stdout.readline().strip())
                assert url.hostname == "127.0.0.1" and url.port and url.fragment
                client = HTTPConnection(url.hostname, url.port, timeout=10)
                try:
                    for path in ("/", "/display.html", "/answer-layout.js"):
                        client.request("GET", path)
                        response = client.getresponse()
                        assert response.status == 200 and response.read()
                    client.request(
                        "POST",
                        "/catalog",
                        "{}",
                        {
                            "Origin": f"http://{url.netloc}",
                            "X-Practice-Key": url.fragment,
                            "Content-Type": "application/json",
                        },
                    )
                    catalog = json.load(client.getresponse())
                    assert [entry["id"] for entry in catalog["entries"]] == [
                        "ai-system-design"
                    ]
                    assert catalog["reports"] and not catalog["question_ratings"]
                finally:
                    client.close()
            finally:
                process.terminate()
                process.wait(timeout=10)
        assert existing.read_bytes() == b"unrelated catalog"
        assert (directory / "scenarios.sqlite3").is_file()
        assert not (directory / "Reports").exists()
        assert not (Path(home) / "Movies").exists()


def check(app, *, offline=False):
    resources = app / "Contents/Resources"
    package = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    version = (resources / "VERSION").read_text().strip()
    assert package["LSUIElement"] and package["CFBundleShortVersionString"] == version
    assert (resources / "RoleplayDesk.icns").stat().st_size > 1000
    assert (resources / "server.pem").read_bytes() == Path(
        "build/server.pem"
    ).read_bytes()
    assert (resources / "REVISION").read_text().strip() == subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True
    ).strip()
    assert not [
        p
        for p in resources.rglob("*")
        if p.suffix in (".key", ".dat", ".sqlite3", ".wav", ".mp4", ".jsonl", ".pyc")
    ]
    for directory in ("mock", ".agents/skills/roleplay-desk"):
        paths = subprocess.check_output(
            ["git", "ls-files", directory], text=True
        ).splitlines()
        for name in paths:
            assert (resources / name).read_bytes() == Path(name).read_bytes(), name
    for path in (resources / "scripts").iterdir():
        assert path.read_bytes() == (Path("scripts") / path.name).read_bytes()
        assert b"ssh " not in path.read_bytes()
    content = (resources / ".agents/skills/roleplay-desk/SKILL.md").read_text()
    for term in ["structured", "HTTPS", "mode 1", "one-question", "two-question"]:
        assert term in content, term
    sys.path.insert(0, str(resources))
    from scripts import companion, practice, preflight
    from src.practice_library import starter_sets

    assert Path(practice.__file__).is_relative_to(resources)
    assert [item["id"] for item in starter_sets()] == ["ai-system-design"]
    assert [path.name for path in (resources / "mock/practice").glob("*.json")] == [
        "ai-system-design.json"
    ]
    assert not any((resources / "mock/practice").rglob("*.pdf"))

    assert not any(resources.rglob("*.eml"))

    assert companion.ROOT == resources / "panel"
    for name in companion.assets(companion.ROOT):
        assert (resources / "panel" / name).read_bytes() == (
            Path("panel") / name
        ).read_bytes(), name
    for path in (
        "scripts/browser_link.py",
        "scripts/browser_trust.py",
        "scripts/practice.py",
        "scripts/practice_form.py",
        "scripts/practice_insights.py",
        "src/practice_library.py",
        "src/web_assets.py",
    ):
        assert (resources / path).read_bytes() == Path(path).read_bytes()
    assert (resources / "src/steps.py").read_bytes() == Path(
        "src/steps.py"
    ).read_bytes()

    assert Path(preflight.__file__).is_relative_to(resources)
    check_practice(resources)
    assert len(preflight.BANK) == 100
    for item in preflight.BANK:
        assert preflight.Check(["drive", "slack"], item["id"]).item == item
    with TemporaryDirectory() as directory:
        pdf = subprocess.check_output(
            [
                str(resources / "scripts/desk"),
                "report",
                "--directory",
                directory,
                "daily",
                "2026-12-26",
                "--timezone",
                "UTC",
            ],
            text=True,
            timeout=30,
        ).strip()
        assert Path(pdf).parent == Path(directory)
        assert Path(pdf).read_bytes().startswith(b"%PDF-")
        assert (Path(directory) / "practice.sqlite3").is_file()
    if not offline:
        status = json.loads(
            subprocess.check_output(
                [str(resources / "scripts/desk"), "health"], text=True, timeout=30
            )
        )
        assert (
            status["version"] == version
            and status["transport"] == "https"
            and not status["busy"]
        )
        print("Verified the idle HTTPS service.")
    subprocess.run(["codesign", "--verify", "--strict", str(app)], check=True)
    print(
        "Verified menu bar app, bundled skill, design practice, 100 prompts, certificate and signature."
    )
    print(
        "Public trust file SHA-256",
        hashlib.sha256((resources / "server.pem").read_bytes()).hexdigest(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument(
        "--offline", action="store_true", help="Skip the Strix health request"
    )
    args = parser.parse_args()
    check(args.app.resolve(), offline=args.offline)
