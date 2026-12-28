"""R1 planning and offline receipt reconciliation. No network or credential code."""

import hashlib
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from .bank import trials
from .files import (
    AUTHORIZED_USD,
    MAX_CALLS,
    USAGE,
    digest,
    fields,
    integer,
    number,
    require,
)
from .intake import COHORTS, evidence_id, plain

LUNA, SOL, ASTRA = "gpt-6-luna", "gpt-6.2-sol", "gpt-6.3-astra"
# Input limit, total output limit (including reasoning), USD per million,
# and the three base cohort ceilings in worksheet order.
RATES = {
    LUNA: (1200, 450, "0.10", "0.50", (422, 369, 265)),
    SOL: (1600, 650, "2", "10", (9, 8, 7)),
    ASTRA: (2200, 900, "8", "40", (1, 1, 2)),
}
R1_LUNA_EXTRA = 10000
R1_ESTIMATE = Decimal("4.26")
RESERVATION = AUTHORIZED_USD
LUNA_EXTRA = MAX_CALLS - sum(RATES[LUNA][4])
HARD_CAP = Decimal("6.00")
REQUIRED = (
    "terms eligibility funds scope capacity prices standard_text_only "
    "coordinator_allocation coverage authorization expiry"
)
HEX = re.compile("[0-9a-f]{64}")


def usd(value):
    try:
        require(
            isinstance(value, str)
            and re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,12})?", value),
            "Expected exact non-negative USD string.",
        )
        return Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Invalid USD.") from exc


def estimate(model, inputs, outputs):
    _, _, inp, out, _ = RATES[model]
    return (inputs * Decimal(inp) + outputs * Decimal(out)) / 1000000


def ceiling(model):
    return estimate(model, *RATES[model][:2])


def text(amount):
    return format(amount, "f") if amount is not None else None


def budget_table():
    base = sum(ceiling(k) * sum(v[4]) for k, v in RATES.items())
    return dict(
        base_usd=text(base),
        nominal_expanded_usd=text(base + ceiling(LUNA) * R1_LUNA_EXTRA),
        r1_rounded_usd=text(R1_ESTIMATE),
        r1_extra_luna=R1_LUNA_EXTRA,
        portfolio_working_usd="85.00",
        portfolio_absolute_usd="100.00",
        max_reservation_usd=text(RESERVATION),
        hard_cap_usd=text(HARD_CAP),
        unit_ceiling_usd={k: text(ceiling(k)) for k in RATES},
        extra_luna_only=LUNA_EXTRA,
    )


def parse_time(value):
    require(isinstance(value, str) and value.endswith("Z"), "Expected exact UTC time.")
    try:
        result = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise ValueError("Invalid UTC time.") from exc
    require(result.tzinfo == timezone.utc, "Expected UTC timestamp.")
    return result


def base_model(value):
    require(isinstance(value, str), "Unsupported model.")
    for model in RATES:
        if re.fullmatch(re.escape(model) + r"(?:-\d{4}-\d{2}-\d{2})?", value):
            return model
    raise ValueError("Unsupported model.")


def reserve(counts, available, previous=None):
    previous = previous or Counter()
    total = Decimal(0)
    for model, rates in RATES.items():
        excess = 0
        for cohort, cap in zip(COHORTS, rates[4]):
            count = counts[model, cohort]
            require(integer(count), "Invalid number of attempts.")
            excess += max(0, count + previous[model, cohort] - cap)
            total += ceiling(model) * count
        require(
            excess <= (LUNA_EXTRA if model == LUNA else 0),
            "Expansion is Luna only. Cohort capacity exceeded.",
        )
    require(
        total <= min(available, RESERVATION, HARD_CAP),
        "Insufficient allocation including worst-case retries.",
    )
    return total


def prior_usage(approval):
    """Prior reservations and charged attempts use the same lane capacity."""
    prior = usd(approval["prior_usd"])
    rows = approval.get("prior_attempts", [])
    require(
        isinstance(rows, list) and (not prior or rows),
        "Supply the prior attempts for this allocation.",
    )
    counts = Counter()
    seen = set()
    for row in rows:
        fields(row, "model cohort request_sha256 attempts")
        model = base_model(row["model"])
        key = (model, row["request_sha256"])
        require(
            row["cohort"] in COHORTS
            and integer(row["attempts"], 1, 2)
            and isinstance(key[1], str)
            and HEX.fullmatch(key[1])
            and key not in seen,
            "Invalid prior exposure.",
        )
        counts[model, row["cohort"]] += row["attempts"]
        seen.add(key)
    return prior, counts, seen


def request_key(item):
    # Model comparisons share an input, but an exact same-model replay needs
    # a different, predeclared observation. Renaming a case does not suffice.
    return digest([item["request"], item["variant"]])


def prepare(manifest, approval, now):
    """Validate a predeclared batch for the authorized owner runner.

    This is a bound on a single run, not a grant balance, credit reservation
    service or instruction to send. The coordinator must serialize allocations.
    """
    fields(
        approval,
        "manifest_sha256 owner run confirmed available_usd prior_usd "
        "expires_at elapsed_limit_s seconds_per_attempt rpm tpm jobs",
        "prior_attempts",
    )
    require(
        approval["manifest_sha256"] == digest(manifest)
        and evidence_id(approval["owner"])
        and isinstance(approval["run"], str)
        and re.fullmatch("[a-z0-9-]{1,48}", approval["run"]),
        "Owner, run or frozen set mismatch.",
    )
    fields(approval["confirmed"], REQUIRED)
    require(
        all(x is True for x in approval["confirmed"].values()),
        "Missing provider or owner confirmation.",
    )
    require(manifest["quality"] is not None, "Missing independent acceptance plan.")
    expiry = parse_time(approval["expires_at"])
    require(
        all(
            integer(approval[k], 1)
            for k in ("rpm", "tpm", "elapsed_limit_s", "seconds_per_attempt")
        ),
        "Unknown provider capacity or elapsed limit.",
    )
    require(now < expiry, "Grant expired.")
    # Never extend an expiring December 29 credit beyond the last civil
    # timezone. This outer bound does not establish the actual expiry.
    require(
        expiry <= datetime(2026, 12, 30, 12, tzinfo=timezone.utc),
        "Expiry outside the R1 window.",
    )
    prior, previous, attempted = prior_usage(approval)
    jobs = approval["jobs"]
    require(
        isinstance(jobs, list) and 0 < len(jobs) <= MAX_CALLS,
        "No useful approved subset.",
    )
    schedule = {t["trial"]: t for t in trials(manifest)}
    rows = {r["id"]: r for r in manifest["cases"]}
    seen, counts, planned = set(), Counter(), []
    duration = 0
    settings = {}
    max_request = 0
    for job in jobs:
        fields(job, "trial model effort retries", "quality_question")
        model = base_model(job["model"])
        max_request = max(max_request, sum(RATES[model][:2]))
    per_minute = min(approval["rpm"], approval["tpm"] // max_request)
    require(per_minute > 0, "Insufficient token rate.")
    # Keep mixed-model windows within both limits, including the final
    # request in a partially filled minute.
    interval = max(approval["seconds_per_attempt"], (60 + per_minute - 1) // per_minute)
    for job in jobs:
        model = base_model(job["model"])
        efforts = ("none", "low") if model == LUNA else ("low", "medium")
        trial = job["trial"]
        require(
            job["effort"] in efforts
            and integer(job["retries"], 0, 1)
            and isinstance(trial, str)
            and trial in schedule
            and (model, trial) not in seen,
            "Unapproved effort, duplicate or unknown trial.",
        )
        if "quality_question" in job:
            require(
                model != LUNA and plain(job["quality_question"], 320),
                "Unexpected quality question.",
            )
        item = schedule[trial]
        setting = (job["model"], job["effort"])
        require(
            settings.setdefault(model, setting) == setting,
            "Freeze one model revision and effort per comparator.",
        )
        identity = (model, request_key(item))
        require(identity not in attempted, "Repeated inference across reservations.")
        attempted.add(identity)
        row = rows[item["case"]]
        require(
            all(
                manifest["sources"][row[k]]["provider"] is True
                for k in ("source", "reference_source")
            ),
            "Missing external evaluation rights.",
        )
        if model != LUNA:
            require(
                (LUNA, trial) in seen and plain(job.get("quality_question"), 320),
                "Premium calls require a prior Luna pair and a predefined quality question.",
            )
        if item["variant"] != "first":
            require(
                (model, item["case"] + "/first") in seen,
                "Repeat requires the primary observation.",
            )
        seen.add((model, trial))
        attempts = 1 + job["retries"]
        counts[model, item["cohort"]] += attempts
        inp, out = RATES[model][:2]
        duration += interval * attempts
        planned.append(
            dict(
                **job,
                request=item["request"],
                input_limit=inp,
                output_limit=out,
                cohort=item["cohort"],
                request_sha256=identity[1],
                minimum_interval_s=interval,
                reserve_usd=text(ceiling(model) * attempts),
            )
        )
    require(
        duration <= approval["elapsed_limit_s"]
        and duration < (expiry - now).total_seconds(),
        "Batch cannot fit before expiry or elapsed limit.",
    )
    maximum = reserve(
        counts, min(usd(approval["available_usd"]), RESERVATION - prior), previous
    )
    return dict(
        usage=USAGE,
        worker=6,
        manifest_sha256=digest(manifest),
        approval_sha256=digest(approval),
        run=approval["run"],
        planned_at=now.isoformat().replace("+00:00", "Z"),
        stop_before=min(expiry, now + timedelta(seconds=approval["elapsed_limit_s"]))
        .isoformat()
        .replace("+00:00", "Z"),
        prior_usd=text(prior),
        max_usd=text(maximum),
        max_attempts=sum(counts.values()),
        jobs=planned,
    )


def meter_payload(run, model, receipt, tokens):
    """The only fields permitted on stdin of the owner-managed meter."""
    fields(tokens, "input cached output")
    require(
        isinstance(receipt, str)
        and HEX.fullmatch(receipt)
        and isinstance(run, str)
        and re.fullmatch("[a-z0-9-]{1,48}", run),
        "Expected a response ID digest and run slug.",
    )
    inp, out = RATES[base_model(model)][:2]
    require(
        integer(tokens["input"], 1, inp)
        and integer(tokens["cached"], 0, tokens["input"])
        and integer(tokens["output"], 0, out),
        "Token bounds exceeded. Reconcile.",
    )
    return dict(worker=6, run=run, receipt=receipt, model=model, **tokens)


def readback(payload, meter):
    fields(meter, "session trace observation environment usage langfuse_usd synthetic")
    env = "aniagents-evaluation"
    trace = hashlib.sha256((env + payload["receipt"]).encode()).hexdigest()[:32]
    observation = hashlib.sha256(trace.encode()).hexdigest()[:16]
    expected = dict(
        input=payload["input"] - payload["cached"], output=payload["output"]
    )
    if payload["cached"]:
        expected["input_cached_tokens"] = payload["cached"]
    require(
        meter["environment"] == env
        and meter["synthetic"] is False
        and meter["session"] == "AG06-20261228-" + payload["run"]
        and meter["trace"] == trace
        and meter["observation"] == observation
        and meter["usage"] == expected
        and all(integer(v) for v in meter["usage"].values())
        and number(meter["langfuse_usd"])
        and meter["langfuse_usd"] > 0,
        "Unverified observation. Keep reservation and reconcile.",
    )
    cost = Decimal(str(meter["langfuse_usd"]))
    require(cost <= ceiling(base_model(payload["model"])), "Meter exceeds reservation.")
    return cost


def zero_cost():
    return dict(
        usage=USAGE,
        budget=budget_table(),
        planned=0,
        requested=0,
        successful=0,
        failed=0,
        withheld=0,
        repeated=0,
        unique_cases=0,
        missing=0,
        input=0,
        cached=0,
        output=0,
        reserved_usd="0",
        outstanding_usd="0",
        langfuse_usd="0",
        uncached_estimate_usd="0",
        settled_usd=None,
        grant_balance_usd=None,
        stop="no-provider-run",
        ledger=[],
    )


def reconcile(plan, import_file):
    """Consume an ordered, already-metered prefix. Never retry inference.

    A failed, timed-out, rate-limited or unmetered attempt terminates the
    prefix. Keep exposure unresolved until separately reconciled.
    """
    fields(import_file, "plan_sha256 observations")
    require(import_file["plan_sha256"] == digest(plan), "Plan mismatch.")
    entries = import_file["observations"]
    require(
        isinstance(entries, list) and len(entries) <= len(plan["jobs"]),
        "Unplanned requests.",
    )
    account, responses = zero_cost(), []
    account.update(
        planned=len(plan["jobs"]),
        requested=len(entries),
        missing=len(plan["jobs"]) - len(entries),
        reserved_usd=plan["max_usd"],
        stop="partial" if len(entries) < len(plan["jobs"]) else "complete",
    )
    total, settled, estimate_full = Decimal(0), Decimal(0), Decimal(0)
    receipts, primary = set(), set()
    ready = parse_time(plan["planned_at"])
    for index, (job, item) in enumerate(zip(plan["jobs"], entries)):
        fields(
            item,
            "trial model status started_at ended_at",
            "text receipt tokens meter settled_usd",
        )
        start, end = parse_time(item["started_at"]), parse_time(item["ended_at"])
        require(
            job["trial"] == item["trial"]
            and job["model"] == item["model"]
            and ready <= start <= end < parse_time(plan["stop_before"]),
            "Out-of-order, expired, over-rate or mismatched observation.",
        )
        ready = max(end, start + timedelta(seconds=job["minimum_interval_s"]))
        primary.add(job["trial"].split("/")[0])
        account["repeated"] += int(not job["trial"].endswith("/first"))
        model = base_model(job["model"])
        response = dict(
            trial=job["trial"],
            candidate=model,
            model=job["model"],
            effort=job["effort"],
            latency_ms=(end - start).total_seconds() * 1000,
            text=None,
            status=item["status"],
            langfuse_usd=None,
        )
        if item["status"] in ("failed", "timeout", "rate-limit"):
            fields(item, "trial model status started_at ended_at")
            require(
                index == len(entries) - 1, "Requests continued after a stop condition."
            )
            account.update(
                failed=1, stop=item["status"], outstanding_usd=job["reserve_usd"]
            )
            settled = None
        else:
            require(
                (item["status"] == "answered" and plain(item.get("text"), 6000))
                or (
                    item["status"] in ("abstained", "withheld")
                    and item.get("text") is None
                ),
                "Invalid response or unsupported content.",
            )
            fields(
                item,
                "trial model status started_at ended_at receipt tokens meter",
                "text settled_usd",
            )
            if item["status"] == "withheld":
                require(
                    index == len(entries) - 1,
                    "Requests continued after withheld content.",
                )
                account.update(stop="withheld", withheld=1)
            payload = meter_payload(
                plan["run"], item["model"], item["receipt"], item["tokens"]
            )
            require(payload["receipt"] not in receipts, "Duplicate provider receipt.")
            receipts.add(payload["receipt"])
            amount = readback(payload, item["meter"])
            total += amount
            estimate_full += estimate(model, payload["input"], payload["output"])
            response.update(text=item.get("text"), langfuse_usd=text(amount))
            for key in ("input", "cached", "output"):
                account[key] += payload[key]
            account["successful"] += 1
            charge = item.get("settled_usd")
            if charge is not None:
                actual = usd(charge)
                require(actual <= ceiling(model), "Settled amount exceeds reservation.")
                if settled is not None:
                    settled += actual
            else:
                settled = None
            account["ledger"].append(
                dict(
                    trial=job["trial"],
                    effort=job["effort"],
                    payload=payload,
                    readback=item["meter"],
                    settled_usd=charge,
                )
            )
        responses.append(response)
    require(total <= usd(plan["max_usd"]), "Plan limit exceeded.")
    account.update(
        unique_cases=len(primary),
        langfuse_usd=text(total),
        uncached_estimate_usd=text(estimate_full),
        settled_usd=text(settled) if entries else None,
    )
    return account, responses
