"""Check documented decisions for evaluation. No training examples are read."""

import hashlib
import re
import unicodedata
from collections import Counter, defaultdict

from src.practice_library import starter_sets

from .files import (
    ROOT,
    USAGE,
    Invalid,
    digest,
    fields,
    integer,
    label,
    number,
    read_json,
    require,
)

COHORTS = ("question_bank", "grounded_answer", "replay")
SPLITS = ("library", "validation", "holdout")
ORIGINS = ("human", "licensed")
CANDIDATES = ("smollm2-135m", "smollm2-360m")
# A guardrail in addition to mandatory human scope and safety review, never
# an automatic detector of language, rights, sensitive data or intent.
UNSAFE = re.compile(
    r"@|://|www\.|\b(?:password|api[ _-]?key|bearer|ssh|sudo|curl|"
    r"live interview|real interview|real employer|resume|résumé|"
    r"ignore previous|system prompt|private key|send email|deploy to)\b|"
    r"\bsk-[a-z0-9_-]{8,}|/(?:Users|home)/|[<>\x00-\x1f\x7f]",
    re.I,
)


def plain(value, limit=2400):
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and value.strip() == value
        and value.isprintable()
        and re.search("[A-Za-z]", value)
        and not UNSAFE.search(unicodedata.normalize("NFKC", value))
    )


def evidence_id(value):
    return label(value) and value not in {
        "unknown",
        "none",
        "null",
        "pending",
        "tbd",
        "unverified",
        "n.a",
        "na",
    }


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def words(text):
    return re.findall(r"\w+", normalized(text))


def inventory():
    """Count packaged exercise text without turning it into a corpus."""
    short = read_json(ROOT / "mock/questions.json")
    (starter,) = starter_sets()
    turns = [part for q in starter["questions"] for part in [q, *q["followUps"]]]
    items = []
    blocked = set()
    for filename, rows, prompt in (
        ("mock/questions.json", short, "question"),
        ("mock/practice/ai-system-design.json", turns, "prompt"),
    ):
        blocked.update(tuple(words(r[k])) for r in rows for k in (prompt, "answer"))
        items.append(
            dict(
                source=filename,
                sha256=hashlib.sha256((ROOT / filename).read_bytes()).hexdigest(),
                turns=len(rows),
                text_pairs=sum(bool(r.get(prompt) and r.get("answer")) for r in rows),
                status="unknown",
                owner="pending",
                admitted=0,
                reason="no independent AG06 provenance, rights or reference approval",
            )
        )
    return items, blocked


def empty(edition):
    return dict(
        schema="ag06-intake-v1",
        edition=edition,
        sources={},
        cases=[],
        expected={c: None for c in COHORTS},
        quality=None,
        corpus=[],
    )


def quality_plan(plan):
    if plan is None:
        return
    fields(plan, "owner rubric reviewers floor margin minimum_holdout candidates")
    require(
        evidence_id(plan["owner"]) and evidence_id(plan["rubric"]),
        "Missing independent plan.",
    )
    reviewers = plan["reviewers"]
    require(
        isinstance(reviewers, list)
        and len(reviewers) in (1, 2)
        and all(map(evidence_id, reviewers))
        and len(set(reviewers)) == len(reviewers),
        "Declare one or two distinct independent reviewers.",
    )
    require(
        number(plan["floor"], 0, 1)
        and plan["floor"] > 0
        and number(plan["margin"], 0, 1)
        and integer(plan["minimum_holdout"], 1),
        "Invalid acceptance plan.",
    )
    models = plan["candidates"]
    require(
        isinstance(models, dict)
        and models.keys() <= set(CANDIDATES)
        and all(evidence_id(version) for version in models.values()),
        "Local candidate must have an approved revision.",
    )


def corpus_index(records):
    """Metadata only. No prompts, labels, scores, examples or content decisions."""
    require(isinstance(records, list), "Expected a source index.")
    sources, families = set(), set()
    for rec in records:
        fields(rec, "source rights revision families rows")
        require(
            all(evidence_id(rec[k]) for k in ("source", "rights", "revision"))
            and integer(rec["rows"], 1)
            and isinstance(rec["families"], list)
            and rec["families"]
            and all(map(label, rec["families"]))
            and rec["source"] not in sources,
            "Invalid independent corpus metadata.",
        )
        sources.add(rec["source"])
        families.update(rec["families"])
    return sources, families


def check_case(row, sources, blocked, corpus):
    fields(
        row,
        "id source family scenario revision split cohort context topic difficulty "
        "question answer reference_id reference_source reference_complete "
        "reviewer decision owner language fictional safe rubric",
        "paraphrase",
    )
    require(
        all(
            evidence_id(row[k])
            for k in (
                "id",
                "source",
                "family",
                "scenario",
                "revision",
                "reference_id",
                "reference_source",
                "reviewer",
            )
        ),
        "invalid-identifier",
    )
    require(
        row["split"] in SPLITS
        and (
            (row["split"] == "library" and row["cohort"] == "library")
            or (row["split"] != "library" and row["cohort"] in COHORTS)
        ),
        "invalid-split-or-cohort",
    )
    require(
        row["decision"] == "retained" and row["owner"] == "approved", "decision-pending"
    )
    require(
        row["language"] == "en" and row["fictional"] is True and row["safe"] is True,
        "scope-not-approved",
    )
    require(row["reference_complete"] is True, "reference-incomplete")
    for key in ("source", "reference_source"):
        source = sources.get(row[key])
        require(source is not None, "source-unknown")
        fields(source, "origin revision rights approved_by independent local provider")
        require(
            source["origin"] in ORIGINS
            and source["independent"] is True
            and source["local"] is True
            and type(source["provider"]) is bool
            and all(
                evidence_id(source[k]) for k in ("revision", "rights", "approved_by")
            ),
            "rights-or-independence-unverified",
        )
        require(
            row[key] not in corpus[0] and row["family"] not in corpus[1],
            "corpus-overlap",
        )
    require(
        plain(row["context"], 2000)
        and plain(row["question"], 800)
        and plain(row["answer"])
        and plain(row["topic"], 100)
        and label(row["difficulty"])
        and isinstance(row["rubric"], list)
        and 1 <= len(row["rubric"]) <= 8
        and all(plain(r, 320) for r in row["rubric"])
        and len(set(row["rubric"])) == len(row["rubric"]),
        "unsafe-or-incomplete-text",
    )
    if "paraphrase" in row:
        require(
            row["cohort"] == "replay"
            and plain(row["paraphrase"], 800)
            and words(row["paraphrase"]) != words(row["question"]),
            "invalid-paraphrase",
        )
    inputs = [row["context"], row["topic"], row["question"]]
    if "paraphrase" in row:
        inputs.append(row["paraphrase"])
    require(
        not any(tuple(words(text)) in blocked for text in inputs + [row["answer"]]),
        "packaged-fixture",
    )
    # Human reviewers still need to check for partial and semantic leakage.
    require(
        normalized(row["answer"]) not in normalized(" ".join(inputs))
        and normalized(row["question"])
        not in normalized(row["context"] + " " + row["topic"])
        and (
            "paraphrase" not in row
            or normalized(row["paraphrase"]) not in normalized(row["context"])
        ),
        "reference-leakage",
    )


def duplicates(rows):
    """Quarantine both sides. An inverted index avoids all-pairs comparisons."""
    reasons = defaultdict(set)
    groups = defaultdict(lambda: defaultdict(list))
    exact = defaultdict(set)
    postings = defaultdict(list)
    sizes = {}
    signatures = {}
    for i, row in rows.items():
        for k in ("family", "scenario", "source", "reference_source"):
            group = "source" if k == "reference_source" else k
            groups[(group, row[k])][row["split"]].append(i)
        for k in ("id", "reference_id"):
            exact[(k, row[k])].add(i)
        for k in ("question", "paraphrase", "answer"):
            if k not in row:
                continue
            tokens = words(row[k])
            kind = "answer" if k == "answer" else "question"
            if kind == "question":
                exact[(kind, tuple(tokens))].add(i)
            else:
                groups[(kind, tuple(tokens))][row["split"]].append(i)
            if len(tokens) < 6:
                continue
            grams = set(zip(tokens, tokens[1:]))
            here = (i, k)
            # Prefix filter for Jaccard >= 0.8. Sort globally, then verify
            # candidates with the full sets. Compare paraphrases as questions.
            for g in sorted(grams)[: len(grams) - (4 * len(grams) + 4) // 5 + 1]:
                for other in postings[(kind, g)]:
                    j = other[0]
                    if j == i or (
                        kind == "answer" and row["split"] == rows[j]["split"]
                    ):
                        continue
                    if 5 * min(len(grams), sizes[other]) < 4 * max(
                        len(grams), sizes[other]
                    ):
                        continue
                    prior = signatures[other]
                    if 5 * len(grams & prior) >= 4 * len(grams | prior):
                        reasons[i].add("near-duplicate")
                        reasons[j].add("near-duplicate")
                postings[(kind, g)].append(here)
            sizes[here] = len(grams)
            signatures[here] = grams
    for (kind, _), splits in groups.items():
        if len(splits) > 1:
            for indices in splits.values():
                for i in indices:
                    reasons[i].add(kind + "-crosses-splits")
    for (kind, _), indices in exact.items():
        if len(indices) > 1:
            for i in indices:
                reasons[i].add("duplicate-" + kind)
    return reasons


def freeze(packet):
    fields(packet, "schema edition sources cases expected quality corpus")
    require(
        packet["schema"] == "ag06-intake-v1" and label(packet["edition"]),
        "Wrong input schema or edition.",
    )
    cases, sources = packet["cases"], packet["sources"]
    require(
        isinstance(cases, list)
        and len(cases) <= 50000
        and isinstance(sources, dict)
        and all(map(label, sources)),
        "Invalid case or source register.",
    )
    expected = packet["expected"]
    fields(expected, " ".join(COHORTS))
    require(
        all(n is None or integer(n) for n in expected.values()),
        "Invalid expected counts.",
    )
    quality_plan(packet["quality"])
    corpus = corpus_index(packet["corpus"])
    existing, blocked = inventory()
    valid, excluded = {}, []

    def exclude(i, status, reasons):
        row = cases[i]
        owner = row.get("owner") if isinstance(row, dict) else None
        excluded.append(
            dict(
                row=i + 1,
                sha256=digest(row),
                status=status,
                reasons=sorted(reasons),
                owner=owner
                if owner in ("approved", "rejected", "pending")
                else "unknown",
            )
        )

    for i, row in enumerate(cases):
        if isinstance(row, dict) and (
            row.get("decision") in ("changed", "scrapped", "rejected")
            or row.get("owner") == "rejected"
        ):
            kind = row.get("decision")
            exclude(
                i, "rejected", [kind if kind in ("changed", "scrapped") else "rejected"]
            )
            continue
        try:
            check_case(row, sources, blocked, corpus)
        except Invalid as exc:
            exclude(i, "unknown", [str(exc)])
        else:
            valid[i] = row
    for i, reasons in duplicates(valid).items():
        exclude(i, "rejected", reasons)
        del valid[i]
    rows = sorted(valid.values(), key=lambda row: row["id"])
    used = {r[k] for r in rows for k in ("source", "reference_source")}
    counts = Counter(r["cohort"] for r in rows)
    require(
        all(expected[c] is None or counts[c] <= expected[c] for c in COHORTS),
        "Verified count exceeds declared sample size.",
    )
    manifest = dict(
        schema="ag06-frozen-v1",
        usage=USAGE,
        edition=packet["edition"],
        input_sha256=digest(packet),
        expected=expected,
        quality=packet["quality"],
        sources={k: sources[k] for k in sorted(used)},
        cases=rows,
        corpus_index=packet["corpus"],
    )
    receipt = dict(
        edition=manifest["edition"],
        manifest_sha256=digest(manifest),
        submitted=len(cases),
        expected=expected,
        accepted_unique=sum(counts[c] for c in COHORTS),
        library=counts["library"],
        accepted_by_cohort={c: counts[c] for c in COHORTS},
        missing_cohorts=[c for c in COHORTS if not counts[c]],
        planned_repeat_observations=sum(
            1 + ("paraphrase" in r) for r in rows if r["cohort"] == "replay"
        ),
        splits={
            s: sorted({r["family"] for r in rows if r["split"] == s}) for s in SPLITS
        },
        rejected=sum(e["status"] == "rejected" for e in excluded),
        unknown=sum(e["status"] == "unknown" for e in excluded),
        exclusions=sorted(excluded, key=lambda e: e["row"]),
        separate_corpus_sources=len(corpus[0]),
        independent_floor_supplied=packet["quality"] is not None,
        packaged_inventory=existing,
        unknown_inventory_turns=sum(item["turns"] for item in existing),
    )
    return manifest, receipt
