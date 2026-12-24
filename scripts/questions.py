"""The short test pairs one prerecorded question with one live microphone reply."""

import json
import re
import secrets
from difflib import SequenceMatcher
from pathlib import Path

BANK = json.loads(
    (Path(__file__).resolve().parents[1] / "mock/questions.json").read_text()
)


def choose(tag=None):
    if tag is None:
        return secrets.choice(BANK)
    for item in BANK:
        if item["id"] == tag:
            return item
    raise ValueError("Expected one question ID from 001 to 100")


def response(item):
    return "\n\n".join(filter(None, (item["prose"], item["detail"], item.get("cost"))))


def normalized(text):
    s = (
        text.lower()
        .replace("256", "two hundred fifty six")
        .replace("95th", "ninety fifth")
        .replace("1", "one")
        .replace("5", "five")
    )
    return re.sub(r"[^a-z0-9]", "", s)


def similarity(a, b):
    return SequenceMatcher(None, normalized(a), normalized(b)).ratio()


def question(events, item=BANK[0]):
    prompts = [e for e in events if e["role"] == "INTERVIEWER"]
    if any(e["role"] == "SAMPLE" for e in events) or any(
        e.get("source") != 0 for e in prompts
    ):
        raise ValueError("Expected a browser prompt and an unscripted mic reply")
    if not prompts:
        return None
    goal = item["question"]
    if len(prompts) > 1 and any(
        similarity(e["text"], goal) > 0.95 for e in prompts[:-1]
    ):
        raise ValueError("Unexpected second question")
    text = " ".join(e["text"] for e in prompts)
    if len(normalized(text)) > len(normalized(goal)) * 1.45:
        raise ValueError("Unexpected extra browser speech")
    if normalized(goal).startswith(normalized(text)) and len(
        normalized(text)
    ) < 0.92 * len(normalized(goal)):
        return None
    score = similarity(text, goal)
    if score < 0.78 or len(normalized(text)) < 0.77 * len(normalized(goal)):
        return None
    # Nearly identical prompts (e.g. strong vs. weak scaling) must not
    # accidentally unlock each other, even if confidence is high.
    if score < 1 and any(
        other != item and similarity(text, other["question"]) >= score for other in BANK
    ):
        return None
    return prompts[-1]


def heard(events, item=BANK[0]):
    q = question(events, item)
    if not q:
        return False
    reply = " ".join(
        e["text"]
        for e in events
        if e["role"] == "YOU" and e.get("source") == 1 and e["at"] > q["at"]
    )
    return len(reply.split()) >= 3 and similarity(reply, item["answer"]) >= 0.69
