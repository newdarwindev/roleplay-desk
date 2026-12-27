"""Read one explicitly selected, completed practice take without changing it."""

import json
import math
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from scripts import questions
from scripts.practice_metrics import UTC

SID = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9]{3}")
DATE_FORMAT = "%Y%m%d-%H%M%S-%f"
LONG_IDS = ("compatibility", "missing-fields")


def _regular(path):
    return not path.is_symlink() and path.is_file()


def unique_fields(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError("Duplicate field in practice evidence")
    return obj


def _load_receipt(home, sid):
    """Read only the allow-listed practice receipt before looking at any media."""
    if not isinstance(sid, str) or not SID.fullmatch(sid):
        raise ValueError("Invalid practice session ID")
    datetime.strptime(sid, DATE_FORMAT)
    folder = home / sid
    path = folder / "check.json"
    if home.is_symlink() or folder.is_symlink() or not _regular(path):
        raise ValueError("Practice receipt is unavailable")
    receipt = json.loads(
        path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields
    )
    if (
        not isinstance(receipt, dict)
        or receipt.get("session") != sid
        or receipt.get("phase") not in ("captured", "passed")
        or receipt.get("mode") not in ("short", "longer")
        or receipt.get("transport") != "https"
    ):
        raise ValueError("Select one completed short or longer practice take")
    qid = receipt.get("question_id")
    if receipt["mode"] == "short":
        # choose(None) would pick a fresh random question instead of the take's.
        if not isinstance(qid, str):
            raise ValueError("Missing practice question ID")
        questions.choose(qid)
    elif qid is not None:
        raise ValueError("Unexpected question ID for two-question practice")
    return folder, receipt


def _tool(name):
    return shutil.which(name) or "/opt/homebrew/bin/" + name


def _run(args, timeout):
    try:
        return subprocess.run(
            args, check=True, capture_output=True, text=True, timeout=timeout
        )
    except (OSError, subprocess.SubprocessError, UnicodeError) as error:
        raise ValueError(
            "Unable to inspect local practice timing. Check FFmpeg and FFprobe"
        ) from error


def _audible(stderr, offset, end):
    """Complement silence spans on a track whose PTS was reset to zero."""
    cursor = max(0.0, offset)
    pending = False
    for event, stamp in re.findall(r"silence_(start|end):\s*([0-9.eE+-]+)", stderr):
        at = min(end, max(cursor, offset + float(stamp)))
        if event == "start" and not pending:
            if at > cursor:
                yield cursor, at
            pending = True
        elif event == "end" and pending:
            cursor = at
            pending = False
    if not pending and cursor < end:
        yield cursor, end


def _timing(media):
    probe = _run(
        [
            _tool("ffprobe"),
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,start_time,duration",
            "-of",
            "json",
            str(media),
        ],
        15,
    )
    try:
        metadata = json.loads(probe.stdout)
        duration = float(metadata["format"]["duration"])
        audio = [s for s in metadata["streams"] if s.get("codec_type") == "audio"]
        if not 0 < duration <= 86400 or len(audio) != 2:
            raise ValueError
        tracks = [(float(s.get("start_time", 0)), float(s["duration"])) for s in audio]
        if any(
            not -duration <= offset <= duration or not 0 < length <= 86400
            for offset, length in tracks
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise ValueError(
            "Practice media must contain two timed audio tracks"
        ) from error

    # As in compress.py, the separate system and microphone tracks precede
    # the mixed export. Audible intervals are suggestions, never auto-approved.
    intervals = []
    for index, kind in enumerate(("interviewer", "candidate")):
        result = _run(
            [
                _tool("ffmpeg"),
                "-nostdin",
                "-hide_banner",
                "-nostats",
                "-i",
                str(media),
                "-vn",
                "-map",
                f"0:a:{index}",
                "-af",
                "asetpts=PTS-STARTPTS,silencedetect=noise=-35dB:d=0.1",
                "-f",
                "null",
                "-",
            ],
            60,
        )
        offset, length = tracks[index]
        for start, stop in _audible(
            result.stderr, offset, min(duration, offset + length)
        ):
            if round(start, 3) < round(stop, 3):
                intervals.append([kind, round(start, 3), round(stop, 3)])
    return duration, intervals


def _transcript(folder, item):
    """Use finalized microphone captions only. ASR 'ms' measures inference latency."""
    path = folder / "captions.jsonl"
    if not _regular(path):
        return None
    try:
        events = [
            json.loads(line, object_pairs_hook=unique_fields)
            for line in path.read_text(encoding="utf-8").splitlines()
        ]
        if (
            not events
            or events[-1]["role"] != "STATUS"
            or events[-1]["text"] != "Session ended"
        ):
            return None
        prompt = questions.question(events, item)
        if not prompt or not math.isfinite(prompt["at"]):
            return None
        return (
            " ".join(
                e["text"].strip()
                for e in events
                if e["role"] == "YOU"
                and e.get("source") == 1
                and math.isfinite(e["at"])
                and e["at"] > prompt["at"]
            ).strip()
            or None
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return None


def _specs(receipt):
    if receipt["mode"] == "short":
        qid = receipt["question_id"]
        yield qid, "bank", "scripted", "bank/" + qid
    else:
        for qid in LONG_IDS:
            yield qid, "v1", "free-form", "practice/" + qid


def draft(home: Path, sid: str, zone: ZoneInfo) -> dict:
    folder, receipt = _load_receipt(Path(home), sid)
    media = folder / "original.mp4"
    if not _regular(media):
        raise ValueError("Original two-track practice media is unavailable")
    duration, intervals = _timing(media)
    started = datetime.strptime(sid, DATE_FORMAT).replace(tzinfo=zone)
    stopped = (started.astimezone(UTC) + timedelta(seconds=duration)).astimezone(zone)
    offsets = iter(start for kind, start, _ in intervals if kind == "candidate")
    rows = []
    for i, (qid, version, kind, source) in enumerate(_specs(receipt), 1):
        rows.append(
            {
                "question_id": qid,
                "disposition": None,
                "revisions": [
                    {
                        "revision_id": version,
                        "kind": kind,
                        "source_ref": source,
                        "reviewed": False,
                    }
                ],
                "attempts": [
                    {
                        "attempt_id": f"reply-{i}",
                        "revision_id": version,
                        "at": next(offsets, 0),
                        "reliable": False,
                    }
                ],
                "changes": [],
            }
        )
    return {
        "mode": receipt["mode"],
        "session_id": sid,
        "scenario_id": "mic-check" if receipt["mode"] == "short" else "two-question",
        "timezone": zone.key,
        "started_at": started.isoformat(),
        "stopped_at": stopped.isoformat(),
        "intervals": intervals,
        "timing_reviewed": False,
        "questions": rows,
    }


def _entry(entries, key, value):
    if isinstance(entries, list) and all(isinstance(e, dict) for e in entries):
        for entry in entries:
            if entry.get(key) == value:
                return entry
    raise ValueError("Practice question or attempt does not match the receipt")


def hydrate(home: Path, record: dict) -> dict:
    """Recheck the receipt. Resolve the bank target and ASR only in memory."""
    folder, receipt = _load_receipt(Path(home), record.get("session_id"))
    rows = record.get("questions")
    specs = list(_specs(receipt))
    if (
        record.get("mode") != receipt["mode"]
        or not isinstance(rows, list)
        or len(rows) != len(specs)
    ):
        raise ValueError("Practice draft does not match its receipt")
    for i, (qid, version, kind, source) in enumerate(specs, 1):
        row = _entry(rows, "question_id", qid)
        revision = _entry(row.get("revisions"), "revision_id", version)
        attempt = _entry(row.get("attempts"), "attempt_id", f"reply-{i}")
        if (
            revision.get("kind") != kind
            or revision.get("source_ref") != source
            or attempt.get("revision_id") != version
        ):
            raise ValueError("Practice revision does not match the receipt")
        if kind == "free-form":
            if any(r.get("kind") != kind for r in row["revisions"]):
                raise ValueError("Longer practice replies are free-form")
            continue
        item = questions.choose(qid)
        if revision.get("reference", item["answer"]) != item["answer"]:
            raise ValueError("Use a new revision to change a bank target")
        revision["reference"] = item["answer"]
        if (
            row.get("disposition") in ("keep", "revise")
            and revision.get("reviewed") is True
            and attempt.get("reliable") is True
            and "transcript" not in attempt
        ):
            text = _transcript(folder, item)
            if text:
                attempt["transcript"] = text
    return record
