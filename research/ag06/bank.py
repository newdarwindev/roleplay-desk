"""A static fictional rehearsal, and baselines which never receive test answers."""

import re
from collections import defaultdict
from html import escape
from pathlib import Path

from src.practice_library import starter_sets

from .intake import normalized, words


def example_cards():
    """Existing Desk starter for a software walkthrough. Never enters freeze()."""
    (starter,) = starter_sets()
    for n, question in enumerate(starter["questions"], 1):
        for part, turn in enumerate((question, *question["followUps"])):
            yield dict(
                id=f"round-{n}-{part}",
                revision=str(starter["revision"]),
                topic=question["topic"],
                difficulty="follow-up" if part else "main",
                context=starter["summary"] if not part else question["prompt"],
                question=turn["prompt"],
                answer=turn["answer"],
                rubric=question["rubric"],
            )


def library_html(manifest=None):
    demo = manifest is None
    cards = (
        list(example_cards())
        if demo
        else [r for r in manifest["cases"] if r["split"] == "library"]
    )
    caption = (
        "Software walkthrough · Desk starter · excluded from evaluation"
        if demo
        else "Local practice · edition " + manifest["edition"]
    )
    sections = []
    for n, row in enumerate(cards, 1):
        criteria = "".join("<li>" + escape(item) + "</li>" for item in row["rubric"])
        item = {
            k: escape(row[k])
            for k in (
                "id",
                "revision",
                "topic",
                "difficulty",
                "context",
                "question",
                "answer",
            )
        }
        sections.append(f"""
        <article id="turn-{n}">
          <div class="meta"><span>{n:02d} &nbsp; {item["topic"]}</span>
            <span>{item["difficulty"]}</span></div>
          <p class="context">{item["context"]}</p>
          <h2>{item["question"]}</h2>
          <details><summary>Reveal the reference answer</summary>
            <p>{item["answer"]}</p>
            <h3>Check your reasoning</h3><ul>{criteria}</ul>
          </details>
          <footer>{item["id"]} · revision {item["revision"]}</footer>
        </article>""")
    body = (
        "".join(sections)
        or "<article>No approved practice cards in this edition.</article>"
    )
    css = Path(__file__).with_name("library.css").read_text(encoding="utf-8")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Question bank · Roleplay Desk</title><style>{css}</style></head>
<body><main>
<header><p class="kicker">ROLEPLAY DESK &nbsp; / &nbsp; FICTIONAL PRACTICE</p>
<h1>Question bank</h1>
<p class="caption">{escape(caption)} · {len(cards)} cards</p>
<p>Read the question aloud. Give your answer before opening the reference.
Switch roles for the next scenario. Both roles are fictional. Nothing is recorded.</p>
</header>
<div class="roles"><input type="checkbox" id="swap"><label for="swap">Swap roles</label>
<span class="forward">Fox asks · Owl answers</span>
<span class="reverse">Owl asks · Fox answers</span></div>
{body}
</main></body></html>"""


def trials(manifest):
    """Return inert input views keyed by case and repeat. No reference field."""
    primary = 0
    for row in manifest["cases"]:
        if row["split"] == "library":
            continue
        primary += 1
        variants = ["first"]
        if row["cohort"] == "replay":
            variants.append("repeat")
            if "paraphrase" in row:
                variants.append("paraphrase")
        for variant in variants:
            request = {k: row[k] for k in ("context", "topic", "difficulty")}
            if row["cohort"] == "question_bank":
                request["task"] = "question"
            else:
                request["task"] = "answer"
                request["question"] = row[
                    "paraphrase" if variant == "paraphrase" else "question"
                ]
            reverse = (primary % 2 == 0) != (variant == "repeat")
            yield dict(
                trial=row["id"] + "/" + variant,
                case=row["id"],
                variant=variant,
                cohort=row["cohort"],
                split=row["split"],
                family=row["family"],
                revision=row["revision"],
                request=request,
                reader="owl" if reverse else "fox",
                candidate="fox" if reverse else "owl",
            )


STOP = set(
    "a an and are be by can do does for from how i in is it of on or should "
    "the this to what when where which why will with would you".split()
)


def terms(text):
    return set(words(text)) - STOP


class LocalBank:
    """Read only the separately authorized practice split. Abstain on ambiguity."""

    def __init__(self, cards):
        self.by_topic = defaultdict(list)
        for row in cards:
            if row["split"] == "library":
                self.by_topic[normalized(row["topic"]), row["difficulty"]].append(row)

    def fixed(self, request):
        pool = self.by_topic.get(
            (normalized(request["topic"]), request["difficulty"]), ()
        )
        if request["task"] == "question":
            return pool[0]["question"] if len(pool) == 1 else None
        # The fixed bank can reuse only an unchanged, complete practice input.
        same = [
            r
            for r in pool
            if all(
                normalized(request[k]) == normalized(r[k])
                for k in ("context", "question")
            )
        ]
        return same[0]["answer"] if len(same) == 1 else None

    def extractive(self, request):
        """Select a fixed question, or one supported sentence. No free-form guesses."""
        if request["task"] == "question":
            pool = self.by_topic.get(
                (normalized(request["topic"]), request["difficulty"]), ()
            )
            candidates = [(r["context"], r["question"]) for r in pool]
            query = terms(request["context"])
        else:
            candidates = [
                (s, s) for s in re.split(r"(?<=[.!?])\s+", request["context"])
            ]
            query = terms(request["question"])
        best, answer = 0, None
        for evidence, text in candidates:
            common = query & terms(evidence)
            if not common:
                continue
            score = len(common) / len(query | terms(evidence))
            if score > best:
                best, answer = score, text
            elif score == best:
                answer = None
        return answer
