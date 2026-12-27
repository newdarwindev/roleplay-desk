"""Publish only the synthetic Strix browser tests from a successful main run."""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "newdarwindev/roleplay-desk"
RUNNER = "strix-roleplay"
MEDIA = tuple(
    f"{flow}.{ext}"
    for flow in ("daily-report", "linked-mock", "practice-library")
    for ext in ("mp4", "jpg")
)
SITE = ("index.html", "guide.js", "guide.css", "icon.png")
ARCHIVE = "test-recordings.zip"
LIMIT = 32 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def metadata(media, revision, run_id):
    require(re.fullmatch(r"[0-9a-f]{40}", revision), "Invalid commit")
    require(re.fullmatch(r"[1-9][0-9]*", str(run_id)), "Invalid run ID")
    for name in MEDIA:
        data = media[name]
        require(0 < len(data) <= LIMIT, "Unexpected media size")
        if name.endswith(".mp4"):
            require(data[4:8] == b"ftyp", "Expected MP4")
        else:
            require(data.startswith(b"\xff\xd8\xff"), "Expected JPEG")
    return {
        "commit": revision,
        "run_url": f"https://github.com/{REPO}/actions/runs/{run_id}",
        "runner": RUNNER,
        "version": (ROOT / "VERSION").read_text().strip(),
        "sha256": {name: sha(media[name]) for name in MEDIA},
    }


def write_json(path, data):
    path.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def package(source, output):
    """Copy an exact allowlist into an empty artifact folder outside the browser."""
    require(os.environ["RUNNER_NAME"] == RUNNER, "Unexpected test runner")
    require(os.environ["GITHUB_REF"] == "refs/heads/main", "Expected main")
    require(
        {path.name for path in source.iterdir()} == set(MEDIA),
        "Unexpected capture files",
    )
    files = {}
    for name in MEDIA:
        path = source / name
        require(path.is_file() and not path.is_symlink(), "Expected regular media file")
        files[name] = path.read_bytes()
    manifest = metadata(files, os.environ["GITHUB_SHA"], os.environ["GITHUB_RUN_ID"])
    output.mkdir(parents=True)
    for name in MEDIA:
        (output / name).write_bytes(files[name])
    write_json(output / "manifest.json", manifest)


def api(route):
    return subprocess.check_output(["gh", "api", f"repos/{REPO}/{route}"])


def verified_archive(revision, run_id):
    """Download the original Actions ZIP. Never extract paths supplied by a ZIP."""
    require(re.fullmatch(r"[1-9][0-9]*", str(run_id)), "Invalid run ID")
    route = f"actions/runs/{run_id}"
    run = json.loads(api(route))
    require(
        run["path"] == ".github/workflows/strix.yml"
        and run["head_sha"] == revision
        and run["head_branch"] == "main"
        and run["event"] in ("push", "workflow_dispatch")
        and run["conclusion"] == "success",
        "Expected successful Strix CI on trusted main at the release revision",
    )
    attempt = run["run_attempt"]
    jobs = json.loads(api(f"{route}/attempts/{attempt}/jobs"))["jobs"]
    require(
        any(
            job["name"] == "test"
            and job["runner_name"] == RUNNER
            and "self-hosted" in job["labels"]
            and "strix" in job["labels"]
            and job["conclusion"] == "success"
            for job in jobs
        ),
        "No passing self-hosted Strix test job",
    )
    name = f"test-recordings-{revision}-{attempt}"
    assets = json.loads(api(f"{route}/artifacts?name={name}"))["artifacts"]
    require(len(assets) == 1, "Expected one recordings artifact for this attempt")
    asset = assets[0]
    require(
        asset["name"] == name and not asset["expired"], "Invalid or expired artifact"
    )
    raw = api(f"actions/artifacts/{asset['id']}/zip")
    require(asset["digest"] == "sha256:" + sha(raw), "Actions ZIP digest mismatch")

    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        expected = {*MEDIA, "manifest.json"}
        require(
            sorted(archive.namelist()) == sorted(expected),
            "Unexpected archive contents",
        )
        require(
            all(item.file_size <= LIMIT for item in archive.infolist()),
            "Oversized file",
        )
        files = {name: archive.read(name) for name in MEDIA}
        manifest = metadata(files, revision, run_id)
        require(
            json.loads(archive.read("manifest.json")) == manifest,
            "Media evidence mismatch",
        )
    manifest["artifact_url"] = f"{manifest['run_url']}/artifacts/{asset['id']}"
    manifest["archive_sha256"] = sha(raw)
    return raw, files, manifest


def publish(output, revision, run_id, site=False):
    raw, files, manifest = verified_archive(revision, run_id)
    if site:
        tag = "v" + manifest["version"]
        release = json.loads(api(f"releases/tags/{tag}"))
        require(
            not release["draft"]
            and not release["prerelease"]
            and any(
                item["name"] == ARCHIVE and item["digest"] == "sha256:" + sha(raw)
                for item in release["assets"]
            ),
            "The release and Actions recordings must match",
        )
        require(json.loads(api(f"commits/{tag}"))["sha"] == revision, "Tag mismatch")
        require(json.loads(api("commits/main"))["sha"] == revision, "Main has moved")
        output.mkdir(parents=True)
        for name in SITE:
            shutil.copyfile(ROOT / "docs" / name, output / name)
        output = output / "replays"
        output.mkdir()
        for name, data in files.items():
            (output / name).write_bytes(data)
        write_json(output / "manifest.json", manifest)
    else:
        output.mkdir(parents=True, exist_ok=True)
    (output / ARCHIVE).write_bytes(raw)
    (output / (ARCHIVE + ".sha256")).write_text(f"{sha(raw)}  {ARCHIVE}\n")
    print(f"Verified {ARCHIVE} from {manifest['run_url']} on {RUNNER} at {revision}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("package")
    create.add_argument("source", type=Path)
    create.add_argument("output", type=Path)
    for command in ("release", "site"):
        publish_parser = commands.add_parser(command)
        publish_parser.add_argument("output", type=Path)
        publish_parser.add_argument("run_id", type=int)
    args = parser.parse_args()
    if args.command == "package":
        package(args.source, args.output)
    else:
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        publish(args.output, head, args.run_id, site=args.command == "site")
