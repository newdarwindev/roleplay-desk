"""Print seven local days of fictional practice for the offline reporting demo."""

import json
from datetime import datetime, timedelta, timezone

TARGET = "We cache frequent lookups to reduce latency during peak traffic."
RETRY = "A retry budget limits duplicate work."


def script(revision_id, reference=TARGET):
    return {
        "revision_id": revision_id,
        "source_ref": "lesson/" + revision_id,
        "kind": "scripted",
        "reference": reference,
        "reviewed": True,
    }


def reply(attempt_id, text, at=90, revision_id="v1"):
    return {
        "attempt_id": attempt_id,
        "revision_id": revision_id,
        "at": at,
        "transcript": text,
        "reliable": True,
    }


def request(event_id, at, kind, old, new, reason):
    return {
        "event_id": event_id,
        "at": at,
        "kind": kind,
        "old_revision": old,
        "new_revision": new,
        "reason": reason,
    }


def session(day=26, minutes=47, errors=1):
    start = datetime(2026, 12, day, 16, 45, tzinfo=timezone(timedelta(hours=4)))
    end = start + timedelta(minutes=minutes + 5)
    transcript = " ".join(TARGET.split()[: 10 - errors])
    return {
        "mode": "practice",
        "session_id": f"demo-{day}",
        "scenario_id": "service-design",
        "timezone": "Asia/Tbilisi",
        "started_at": start.isoformat(),
        "stopped_at": end.isoformat(),
        "timing_reviewed": True,
        "intervals": [
            ["setup", 0, 60],
            ["interviewer", 0, 180 + minutes * 15],
            ["candidate", 120 + minutes * 15, minutes * 60 + 120],
            ["pause", 16 * 60, 17 * 60],
            ["idle", minutes * 60 + 120, minutes * 60 + 300],
        ],
        "questions": [
            {
                "question_id": "cache",
                "disposition": "keep",
                "revisions": [script("v1")],
                "attempts": [reply("first", transcript)],
            }
        ],
    }


def week():
    records = [
        session(day, duration, errors)
        for day, duration, errors in (
            (20, 20, 3),
            (21, 32, 2),
            (23, 45, 2),
            (24, 28, 3),
            (25, 39, 1),
            (26, 47, 1),
        )
    ]
    questions = records[-1]["questions"]
    questions[0].update(
        disposition="revise",
        revisions=[script("v1"), script("v2", RETRY)],
        attempts=[
            reply(
                "first",
                "We cache repeated lookups to reduce latency during peak traffic.",
            ),
            reply("second", "A retry budget limits extra duplicate work.", 950, "v2"),
        ],
        changes=[
            request(
                "rewrite", 840, "wording", "v1", "v2", "Focus on the cost of retries."
            )
        ],
    )
    questions.extend(
        [
            {
                "question_id": "storage",
                "disposition": "scrap",
                "revisions": [script("v1")],
                "attempts": [reply("discard", TARGET, 1110)],
                "changes": [
                    request(
                        "remove",
                        1210,
                        "scrap",
                        "v1",
                        None,
                        "Already covered in the warm-up.",
                    )
                ],
            },
            {
                "question_id": "tradeoffs",
                "disposition": "revise",
                "revisions": [
                    {
                        "revision_id": v,
                        "source_ref": "cases/" + v,
                        "kind": "free-form",
                        "rubric_version": "tradeoffs-1",
                    }
                    for v in ("v1", "v2", "v3")
                ],
                "attempts": [
                    {
                        "attempt_id": "discussion",
                        "at": 1800,
                        "revision_id": "v3",
                        "rubric_result": "partial",
                    }
                ],
                "changes": [
                    request(
                        "level",
                        1300,
                        "difficulty",
                        "v1",
                        "v2",
                        "Include a multi-region failure.",
                    ),
                    request(
                        "detail",
                        1400,
                        "follow_up",
                        "v2",
                        "v3",
                        "Ask how to measure recovery time.",
                    ),
                ],
            },
            {
                "question_id": "capacity",
                "disposition": "keep",
                "revisions": [script("v1")],
                "attempts": [reply("final", None, 2410)],
            },
        ]
    )
    return records


if __name__ == "__main__":
    print(json.dumps(week(), indent=2))
