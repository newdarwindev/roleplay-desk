"""Software-only cases assembled from existing repository test constants.

The fixture origin is rejected by the ordinary CLI. Tests opt into that
origin in process only. No real data, approval, receipts or model outputs.
"""

import hashlib
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from research.ag06 import budget
from research.ag06.files import digest
from research.ag06.intake import empty, freeze
from tests.test_practice_composer import composed
from tests.test_practice_library import EXERCISE, REQUEST

NOW = datetime(2026, 12, 28, 9, tzinfo=timezone.utc)


def packet():
    data = empty("software-test")
    data["quality"] = dict(
        owner="test-owner",
        rubric="test-version",
        reviewers=["test-one", "test-two"],
        floor=0.7,
        margin=0.1,
        minimum_holdout=2,
        candidates={"smollm2-135m": "test-weights"},
    )
    flow = composed()["questions"][0]
    for role, example in [
        ("library", EXERCISE),
        ("question_bank", flow),
        ("grounded_answer", flow["followUps"][1]),
        ("replay", EXERCISE["followUps"][0]),
    ]:
        tag = role.replace("_", "-")
        source = "fixture-" + tag
        data["sources"][source] = dict(
            origin="test-only",
            revision="test",
            rights="test-only",
            approved_by="test-only",
            independent=True,
            local=True,
            provider=True,
        )
        row = dict(
            id=tag,
            source=source,
            family=tag,
            scenario=tag,
            revision="test",
            split="library" if tag == "library" else "holdout",
            cohort=role,
            context=REQUEST["request"]
            if role != "grounded_answer"
            else composed()["summary"],
            topic=EXERCISE["topic"],
            difficulty="test",
            question=example["prompt"],
            answer=example["answer"],
            reference_id="ref-" + tag,
            reference_source=source,
            reference_complete=True,
            reviewer="test-only",
            decision="retained",
            owner="approved",
            language="en",
            fictional=True,
            safe=True,
            rubric=EXERCISE["rubric"],
        )
        if role == "replay":
            row["paraphrase"] = flow["followUps"][0]["prompt"]
        data["cases"].append(row)
    return data


class SoftwareTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        origins = patch("research.ag06.intake.ORIGINS", ("test-only",))
        origins.start()
        self.addCleanup(origins.stop)
        self.data = packet()
        self.manifest, self.intake = freeze(self.data)
        self.assertEqual(self.intake["accepted_unique"], 3, self.intake["exclusions"])


def job(trial="replay/first", model=budget.LUNA, **changes):
    return dict(trial=trial, model=model, effort="low", retries=0) | changes


def approval(manifest, **changes):
    return (
        dict(
            manifest_sha256=digest(manifest),
            owner="test-only",
            run="test-only",
            confirmed=dict.fromkeys(budget.REQUIRED.split(), True),
            available_usd="4.53",
            prior_usd="0",
            expires_at="2026-12-28T12:00:00Z",
            elapsed_limit_s=1800,
            seconds_per_attempt=5,
            rpm=60,
            tpm=10000,
            jobs=[job()],
        )
        | changes
    )


def observation(item, seconds=0, cached=0):
    def utc(offset):
        return (
            (NOW + timedelta(seconds=seconds + offset))
            .isoformat()
            .replace("+00:00", "Z")
        )

    def sha(data):
        return hashlib.sha256(data.encode()).hexdigest()

    receipt = sha("synthetic-meter-" + str(seconds))
    env = "aniagents-evaluation"
    trace = sha(env + receipt)[:32]
    usage = dict(input=36 - cached, output=14)
    if cached:
        usage["input_cached_tokens"] = cached
    return dict(
        model=item["model"],
        trial=item["trial"],
        started_at=utc(0),
        ended_at=utc(1),
        status="answered",
        text=EXERCISE["answer"],
        receipt=receipt,
        tokens=dict(input=36, output=14, cached=cached),
        meter=dict(
            synthetic=False,
            environment=env,
            trace=trace,
            observation=sha(trace)[:16],
            session="AG06-20261228-test-only",
            usage=usage,
            langfuse_usd=0.0000106,
        ),
    )


def sheets(blind):
    return [
        dict(
            packet_sha256=digest(blind),
            reviewer=name,
            ratings=[
                dict(
                    blind_id=entry["blind_id"],
                    axes=dict.fromkeys(entry["axes"], True),
                    accepted=True,
                    errors=[],
                    minutes=0.5,
                )
                for entry in blind["items"]
            ],
        )
        for name in ("test-one", "test-two")
    ]
