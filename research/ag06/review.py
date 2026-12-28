"""Blind human review. Mechanical text agreement is never a semantic grade."""

import random
import secrets
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import combinations

from .budget import text
from .files import USAGE, digest, fields, label, number, require
from .intake import COHORTS, normalized
from .statistics import kappa, paired, percentile, ratio, wilson

QUESTION_AXES = ("coherence", "topic_fidelity", "difficulty", "no_answer_leakage")
ANSWER_AXES = ("grounding", "technical_accuracy", "reference_fidelity", "clarity")


def target(case):
    return case["question" if case["cohort"] == "question_bank" else "answer"]


def blind(manifest, schedule, responses):
    """Assign unguessable IDs independent of order, text, effort and model."""
    cases = {c["id"]: c for c in manifest["cases"]}
    entries = []
    first = {
        (r["candidate"], r["trial"]): r["text"]
        for r in responses
        if r["status"] == "answered"
    }
    for row in responses:
        if row["status"] != "answered":
            continue
        trial = schedule[row["trial"]]
        case = cases[trial["case"]]
        axes = list(QUESTION_AXES if case["cohort"] == "question_bank" else ANSWER_AXES)
        previous = None
        if trial["variant"] != "first":
            previous = first.get((row["candidate"], trial["case"] + "/first"))
            if previous is not None:
                axes.append("equivalent")
        row["blind_id"] = secrets.token_hex(16)
        entries.append(
            dict(
                blind_id=row["blind_id"],
                request=trial["request"],
                response=row["text"],
                reference=target(case),
                previous=previous,
                rubric=case["rubric"],
                axes=axes,
            )
        )
    random.SystemRandom().shuffle(entries)
    return dict(
        usage=USAGE,
        rubric=manifest["quality"]["rubric"] if manifest["quality"] else None,
        items=entries,
    )


def ratings_for(plan, packet, reviews):
    require(plan is not None, "No independent review plan.")
    index = {r["blind_id"]: r for r in packet["items"]}
    require(isinstance(reviews, list), "Expected a collection of review sheets.")
    decisions = defaultdict(dict)
    for sheet in reviews:
        fields(sheet, "packet_sha256 reviewer ratings")
        reviewer = sheet["reviewer"]
        require(
            sheet["packet_sha256"] == digest(packet)
            and reviewer in plan["reviewers"]
            and isinstance(sheet["ratings"], list),
            "Review is unplanned or refers to a different packet.",
        )
        for record in sheet["ratings"]:
            fields(record, "blind_id accepted axes errors minutes")
            key = record["blind_id"]
            require(
                isinstance(key, str)
                and key in index
                and reviewer not in decisions[key],
                "Unknown or repeated independent rating.",
            )
            fields(record["axes"], " ".join(index[key]["axes"]))
            require(
                type(record["accepted"]) is bool
                and all(type(v) is bool for v in record["axes"].values())
                and number(record["minutes"], 0, 1440)
                and isinstance(record["errors"], list)
                and all(label(tag) for tag in record["errors"])
                and len(set(record["errors"])) == len(record["errors"])
                and (record["accepted"] or record["errors"]),
                "Invalid rating, missing rejection reason or correction time.",
            )
            decisions[key][reviewer] = record
    return decisions


def judgment(row, decisions, plan):
    if row["status"] == "abstained":
        return False, []
    votes = decisions.get(row.get("blind_id"), {})
    if len(votes) != len(plan["reviewers"]):
        return None, []
    pair = [votes[who] for who in plan["reviewers"]]
    return all(v["accepted"] for v in pair), pair


def consistency(rows, schedule, decisions, plan):
    index = {r["trial"]: r for r in rows}
    result = {}
    for variant in ("repeat", "paraphrase"):
        eligible = exact = same = independently_accepted = same_accepted = (
            equivalent
        ) = reviewed = 0
        for row in rows:
            t = schedule[row["trial"]]
            if t["variant"] != variant:
                continue
            original = index.get(t["case"] + "/first")
            if (
                not original
                or row["status"] != "answered"
                or original["status"] != "answered"
            ):
                continue
            eligible += 1
            exact += row["text"] == original["text"]
            normalized_equal = normalized(row["text"]) == normalized(original["text"])
            same += normalized_equal
            accepted, votes = judgment(row, decisions, plan)
            if votes:
                reviewed += 1
                equivalent += all(v["axes"]["equivalent"] for v in votes)
            if accepted and judgment(original, decisions, plan)[0]:
                independently_accepted += 1
                same_accepted += normalized_equal
        result[variant] = dict(
            pairs=eligible,
            byte_exact=ratio(exact, eligible),
            normalized=ratio(same, eligible),
            accepted_pairs=independently_accepted,
            normalized_if_accepted=ratio(same_accepted, independently_accepted),
            reviewed_pairs=reviewed,
            human_equivalence=ratio(equivalent, reviewed),
        )
    return result


def summarize(expected, rows, cases, decisions, plan):
    """Use the declared reviewer panel per retained response. Coverage always uses the planned denominator."""
    answered = reviewed = accepted = exact = matched = 0
    axes, errors = defaultdict(list), Counter()
    agreements, corrections, latencies = [], [], []
    for row in rows:
        latencies.append(row["latency_ms"])
        if row["status"] != "answered":
            continue
        answered += 1
        case = cases[row["trial"].split("/")[0]]
        goal = target(case)
        exact += row["text"] == goal
        matched += normalized(row["text"]) == normalized(goal)
        ok, pair = judgment(row, decisions, plan)
        if pair:
            reviewed += 1
            accepted += int(ok)
            if len(pair) == 2:
                agreements.append(tuple(v["accepted"] for v in pair))
        for vote in decisions.get(row["blind_id"], {}).values():
            corrections.append(vote["minutes"])
            errors.update(vote["errors"])
            for axis, value in vote["axes"].items():
                axes[axis].append(value)
    abstained = sum(row["status"] == "abstained" for row in rows)
    withheld = sum(row["status"] == "withheld" for row in rows)
    complete = expected > 0 and expected == reviewed + abstained
    return dict(
        eligible=expected,
        observed=len(rows),
        missing=expected - len(rows),
        answered=answered,
        abstained=abstained,
        withheld=withheld,
        failed=len(rows) - answered - abstained - withheld,
        answer_coverage=ratio(answered, expected),
        exact_fidelity=ratio(exact, answered),
        normalized_fidelity=ratio(matched, answered),
        p50_ms=percentile(latencies, 0.5),
        p95_ms=percentile(latencies, 0.95),
        reviewed=reviewed,
        accepted=accepted,
        pending_reviews=answered - reviewed,
        acceptance=ratio(accepted, expected) if complete else None,
        wilson_95=wilson(accepted, expected) if complete else None,
        kappa=kappa(agreements),
        paired_reviews=len(agreements),
        disagreements=sum(x != y for x, y in agreements) if agreements else None,
        rubric={
            axis: dict(votes=len(v), pass_rate=sum(v) / len(v))
            for axis, v in axes.items()
        },
        errors=dict(errors),
        correction_minutes=sum(corrections) if corrections else None,
    )


def score(manifest, schedule, responses, packet, reviews=()):
    plan = manifest["quality"]
    decisions = ratings_for(plan, packet, list(reviews)) if plan else {}
    require(plan is not None or not reviews, "No review plan.")
    cases = {case["id"]: case for case in manifest["cases"]}
    candidates = defaultdict(list)
    for row in responses:
        candidates[row["candidate"]].append(row)
    summary, primary, comparisons = {}, {}, []
    holdout = {
        k: t
        for k, t in schedule.items()
        if t["split"] == "holdout" and t["variant"] == "first"
    }
    for name, rows in sorted(candidates.items()):

        def subset(group):
            return summarize(
                len(group),
                [r for r in rows if r["trial"] in group],
                cases,
                decisions,
                plan,
            )

        first = {r["trial"]: r for r in rows if r["trial"] in holdout}
        primary[name] = first
        h = subset(holdout)
        measured = (
            h["acceptance"] is not None
            and h["reviewed"] > 0
            and h["eligible"] >= plan["minimum_holdout"]
        )
        h["floor"] = plan["floor"]
        h["at_floor"] = h["acceptance"] >= plan["floor"] if measured else None
        h["lower_bound_at_floor"] = (
            h["wilson_95"][0] >= plan["floor"] if measured else None
        )
        h["families"] = len({t["family"] for t in holdout.values()})
        h["per_family"] = {
            family: summarize(
                len(ids), [first[k] for k in ids if k in first], cases, decisions, plan
            )
            for family, ids in by_family(holdout).items()
        }
        overall = subset(schedule)
        total = sum(
            (Decimal(r["langfuse_usd"]) for r in rows if r["langfuse_usd"] is not None),
            Decimal(0),
        )
        overall["metered_usd_per_accept"] = (
            text(total / overall["accepted"])
            if overall["accepted"]
            and not overall["failed"]
            and not overall["pending_reviews"]
            and not overall["missing"]
            and not overall["withheld"]
            else None
        )
        summary[name] = dict(
            all_observations=overall,
            holdout_primary=h,
            validation_primary=subset(
                {
                    k
                    for k, t in schedule.items()
                    if t["split"] == "validation" and t["variant"] == "first"
                }
            ),
            cohorts={
                c: subset({k for k, t in schedule.items() if t["cohort"] == c})
                for c in COHORTS
            },
            replay=consistency(rows, schedule, decisions, plan),
        )
    for a, b in combinations(sorted(primary, key=lambda v: (v != "fixed", v)), 2):
        matches = []
        for k in sorted(primary[a].keys() & primary[b].keys()):
            ra, rb = primary[a][k], primary[b][k]
            x, y = (judgment(r, decisions, plan)[0] for r in (ra, rb))
            if x is not None and y is not None:
                matches.append(
                    (
                        holdout[k]["family"],
                        int(y) - int(x),
                        float(rb["langfuse_usd"]) - float(ra["langfuse_usd"]),
                    )
                )
        comparisons.append(
            dict(
                baseline=a,
                candidate=b,
                holdout_primary=len(holdout),
                paired=paired(matches, plan["margin"]),
            )
        )
    return dict(
        candidates=summary,
        paired_holdout=comparisons,
        independent_ratings=sum(map(len, decisions.values())),
        independent_decision="review-recorded" if decisions else "unknown",
    )


def by_family(holdout):
    groups = defaultdict(list)
    for key, t in holdout.items():
        groups[t["family"]].append(key)
    return groups
