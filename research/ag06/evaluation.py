"""Reproducible offline experiment and private, separate evidence artifacts."""

import platform
from collections import Counter
from datetime import datetime, timezone
from time import perf_counter_ns

from .bank import LocalBank, trials
from .budget import parse_time, prepare, reconcile, zero_cost
from .files import (
    USAGE,
    digest,
    fields,
    label,
    number,
    read_json,
    require,
    save,
    verify,
)
from .intake import COHORTS, freeze, plain
from .review import blind, score


def load_frozen(directory):
    verify(directory)
    manifest = read_json(directory / "manifest.json")
    receipt = read_json(directory / "intake.json")
    require(receipt.get("manifest_sha256") == digest(manifest), "Freeze mismatch.")
    # Re-apply current scope and exclusion checks even for an imported freeze.
    fields(
        manifest,
        "schema usage edition input_sha256 expected quality sources cases corpus_index",
    )
    clean, clean_counts = freeze(
        dict(
            schema="ag06-intake-v1",
            corpus=manifest["corpus_index"],
            **{
                k: manifest[k]
                for k in ("edition", "sources", "cases", "expected", "quality")
            },
        )
    )
    clean["input_sha256"] = manifest["input_sha256"]
    require(clean == manifest, "Frozen entries no longer satisfy intake.")
    for field in (
        "edition",
        "expected",
        "accepted_unique",
        "accepted_by_cohort",
        "library",
        "missing_cohorts",
        "planned_repeat_observations",
        "splits",
        "independent_floor_supplied",
        "separate_corpus_sources",
    ):
        require(
            clean_counts[field] == receipt.get(field), "Frozen count or split mismatch."
        )
    require(
        receipt["submitted"] == len(manifest["cases"]) + len(receipt["exclusions"])
        and receipt["rejected"] + receipt["unknown"] == len(receipt["exclusions"]),
        "Exclusion count mismatch.",
    )
    return manifest, receipt


def local_responses(manifest, schedule):
    bank = LocalBank(manifest["cases"])
    for method in (bank.fixed, bank.extractive):
        for trial, item in schedule.items():
            before = perf_counter_ns()
            response = method(item["request"])
            duration = (perf_counter_ns() - before) / 1_000_000
            yield dict(
                trial=trial,
                candidate=method.__name__,
                model=method.__name__ + "-v1",
                effort="none",
                latency_ms=duration,
                text=response,
                status="answered" if response is not None else "abstained",
                langfuse_usd="0",
            )


def import_local(manifest, schedule, batch):
    fields(batch, "usage manifest_sha256 model revision hardware observations")
    model = batch["model"]
    require(
        batch["usage"] == USAGE
        and batch["manifest_sha256"] == digest(manifest)
        and label(model)
        and label(batch["revision"])
        and manifest["quality"]["candidates"].get(model) == batch["revision"]
        and (batch["hardware"] is None or label(batch["hardware"]))
        and isinstance(batch["observations"], list)
        and batch["observations"],
        "Missing or unapproved local candidate batch.",
    )
    seen = set()
    for item in batch["observations"]:
        fields(item, "trial status text latency_ms request_sha256")
        trial = item["trial"]
        require(
            isinstance(trial, str)
            and trial in schedule
            and trial not in seen
            and item["request_sha256"] == digest(schedule[trial]["request"])
            and number(item["latency_ms"])
            and (
                (item["status"] == "answered" and plain(item["text"], 6000))
                or (item["status"] in ("abstained", "failed") and item["text"] is None)
            ),
            "Invalid, repeated or mismatched local prediction.",
        )
        seen.add(trial)
        yield dict(
            **item,
            candidate=model,
            model=model,
            revision=batch["revision"],
            hardware=batch["hardware"],
            effort="none",
            langfuse_usd="0",
        )


def import_provider(manifest, directory, observations):
    verify(directory)
    plan = read_json(directory / "plan.json")
    approval = read_json(directory / "approval.json")
    require(
        plan == prepare(manifest, approval, parse_time(plan["planned_at"])),
        "Plan no longer matches its authorization.",
    )
    return reconcile(plan, read_json(observations))


def evaluate(manifest, intake, output, local=(), plan_dir=None, provider=None):
    beginning = perf_counter_ns()
    schedule = {t["trial"]: t for t in trials(manifest)}
    require(
        bool(plan_dir) == bool(provider),
        "Supply plan and metered observations together.",
    )
    stops = []
    if not schedule:
        stops.append("no-verified-cases")
    if manifest["quality"] is None:
        stops.append("no-independent-acceptance-plan")
    responses, costs = [], zero_cost()
    if stops:
        require(not local and not plan_dir, "Comparison gates are closed.")
    else:
        responses.extend(local_responses(manifest, schedule))
        seen = set()
        for path in local:
            batch = read_json(path)
            predictions = list(import_local(manifest, schedule, batch))
            require(batch["model"] not in seen, "Repeated candidate batch.")
            seen.add(batch["model"])
            responses.extend(predictions)
        if plan_dir:
            costs, external = import_provider(manifest, plan_dir, provider)
            responses.extend(external)
    packet = blind(manifest, schedule, responses)
    run = dict(
        schema="ag06-run-v1",
        usage=USAGE,
        edition=manifest["edition"],
        manifest_sha256=digest(manifest),
        packet_sha256=digest(packet),
        utc=datetime.now(timezone.utc).isoformat(),
        stops=stops,
        platform=dict(
            os=platform.system(),
            arch=platform.machine(),
            python=platform.python_version(),
            processor=platform.processor() or None,
            gpu_hours=None,
            energy_wh=None,
        ),
        unique_cases=intake["accepted_unique"],
        trials=len(schedule),
        expected=intake["expected"],
        accepted_by_cohort=intake["accepted_by_cohort"],
        rejected=intake["rejected"],
        unknown=intake["unknown"],
        inventory_unknown=intake["unknown_inventory_turns"],
        repeats=sum(t["variant"] != "first" for t in schedule.values()),
        missing_cohorts=intake["missing_cohorts"],
        model_observations=dict(Counter(r["candidate"] for r in responses)),
        comparison_elapsed_ms=(perf_counter_ns() - beginning) / 1_000_000,
    )
    # Null fields keep blank worksheets distinguishable from independent ratings.
    if packet["items"]:
        for index, reviewer in enumerate(manifest["quality"]["reviewers"], 1):
            template = dict(
                packet_sha256=run["packet_sha256"],
                reviewer=reviewer,
                ratings=[
                    dict(
                        blind_id=item["blind_id"],
                        accepted=None,
                        axes=dict.fromkeys(item["axes"]),
                        minutes=None,
                        errors=[],
                    )
                    for item in packet["items"]
                ],
            )
            save(output / f"blank-review-{index}.json", template)
    for key, value in dict(
        run=run,
        intake=intake,
        manifest=manifest,
        trials=list(schedule.values()),
        responses=responses,
        blind=packet,
        costs=costs,
    ).items():
        save(output / (key + ".json"), value)
    return report(output, run, manifest, schedule, responses, packet, costs)


def rescore(directory, output, reviews):
    verify(directory)
    run, manifest, responses, packet, costs = (
        read_json(directory / (name + ".json"))
        for name in ("run", "manifest", "responses", "blind", "costs")
    )
    require(
        run["schema"] == "ag06-run-v1"
        and run["manifest_sha256"] == digest(manifest)
        and run["packet_sha256"] == digest(packet)
        and run["usage"] == USAGE,
        "Run evidence mismatch.",
    )
    schedule = {t["trial"]: t for t in trials(manifest)}
    sheets = [read_json(path) for path in reviews]
    result = report(output, run, manifest, schedule, responses, packet, costs, sheets)
    save(output / "reviews.json", sheets)
    return result


def report(output, run, manifest, schedule, responses, packet, costs, reviews=()):
    metrics = score(manifest, schedule, responses, packet, reviews)
    result = dict(
        usage=USAGE,
        run_sha256=digest(run),
        response_sha256=digest(responses),
        packet_sha256=digest(packet),
        review_sha256=digest(reviews),
        **metrics,
    )
    save(output / "metrics.json", result)
    (output / "report.md").write_text(markdown(run, metrics, costs), encoding="utf-8")
    return result


def display(value):
    if value is None:
        return "unknown"
    if isinstance(value, float):
        return f"{value:.5g}"
    if isinstance(value, list):
        return " to ".join(map(display, value))
    return str(value)


def markdown(run, metrics, costs):
    lines = [
        "# AG06 · Local mock Q&A",
        "",
        f"Edition `{run['edition']}` · evaluation only · fictional English text",
        "",
        f"Frozen manifest `{run['manifest_sha256']}`",
        "",
        f"{run['unique_cases']} unique cases and {run['repeats']} scheduled repeat observations. "
        f"Missing cohorts · {', '.join(run['missing_cohorts']) or 'none'}.",
        f"Case submissions excluded · {run['rejected']} rejected and {run['unknown']} unknown. "
        f"Separately, {run['inventory_unknown']} packaged turns lack independent release.",
        "",
        "| Cohort | Expected unique | Verified unique |",
        "| --- | ---: | ---: |",
        *(
            f"| {c} | {display(run['expected'][c])} | {run['accepted_by_cohort'][c]} |"
            for c in COHORTS
        ),
        "",
        f"Independent ratings received · {metrics['independent_ratings']}. "
        f"Review status · {metrics['independent_decision']}.",
        "",
    ]
    if run["stops"]:
        lines.extend(
            [
                "**Comparison held** · " + ", ".join(run["stops"]),
                "",
                "No quality, latency, uncertainty or model suitability estimate is available.",
                "",
            ]
        )
    for name, result in metrics["candidates"].items():
        lines.extend(
            [
                "## " + name,
                "",
                "| Scope | Eligible | Answered | Abstained | Failed | Missing | Reviewed | Accepted | Acceptance | 95% Wilson |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
            ]
        )
        for title, row in (
            ("All observations", result["all_observations"]),
            ("Validation, first", result["validation_primary"]),
            ("Holdout, first", result["holdout_primary"]),
            *((c, result["cohorts"][c]) for c in COHORTS),
        ):
            values = [
                row[k]
                for k in (
                    "eligible",
                    "answered",
                    "abstained",
                    "failed",
                    "missing",
                    "reviewed",
                    "accepted",
                    "acceptance",
                    "wilson_95",
                )
            ]
            lines.append("| " + title + " | " + " | ".join(map(display, values)) + " |")
        hold = result["holdout_primary"]
        all_rows = result["all_observations"]
        lines.extend(
            [
                "",
                f"Holdout floor {hold['floor']}. Point estimate at floor · {display(hold['at_floor'])}. "
                f"Lower bound at floor · {display(hold['lower_bound_at_floor'])}.",
                f"Latency p50 / p95 · {display(all_rows['p50_ms'])} / {display(all_rows['p95_ms'])} ms. "
                f"Exact reference fidelity · {display(all_rows['exact_fidelity'])}. "
                f"Reviewer kappa · {display(all_rows['kappa'])}.",
                "",
            ]
        )
        for kind, stats in result["replay"].items():
            lines.append(
                f"- {kind.capitalize()} · {stats['pairs']} pairs, "
                f"exact {display(stats['byte_exact'])}, human equivalence {display(stats['human_equivalence'])}"
            )
        lines.append("")
    if metrics["paired_holdout"]:
        lines.extend(
            [
                "## Paired holdout",
                "",
                "Differences use the second candidate minus the first. Intervals resample whole families.",
                "",
                "| Pair | Matched / eligible | Acceptance difference | 95% interval | McNemar p |",
                "| --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for item in metrics["paired_holdout"]:
            pair = item["paired"] or {}
            lines.append(
                f"| {item['baseline']} / {item['candidate']} | {pair.get('paired_cases', 0)} / {item['holdout_primary']} "
                f"| {display(pair.get('delta_acceptance'))} | {display(pair.get('family_bootstrap_95'))} "
                f"| {display(pair.get('mcnemar_exact_p'))} |"
            )
        lines.append("")
    lines.extend(
        [
            "## Evaluation costs",
            "",
            f"Current cumulative authorization USD {costs['budget']['max_reservation_usd']} including prior spend, "
            f"open reservations and retries. Portfolio working amount USD {costs['budget']['portfolio_working_usd']}. "
            f"Original R1 estimate USD {costs['budget']['r1_rounded_usd']}. Expansion is Luna only.",
            f"{costs['planned']} planned, {costs['requested']} attempted, {costs['successful']} successful, "
            f"{costs['failed']} failed, {costs['withheld']} successful responses withheld. Stop reason · {costs['stop']}.",
            f"Input {costs['input']} including {costs['cached']} cached. Output {costs['output']} including reasoning.",
            f"Reserved USD {costs['reserved_usd']}. Unresolved exposure USD {costs['outstanding_usd']}. "
            f"Uncached estimate USD {costs['uncached_estimate_usd']}. Modeled USD {costs['langfuse_usd']}. Settled USD {display(costs['settled_usd'])}.",
            "Available grant balance is unknown. No local compute cost estimate.",
            "",
            "Agreement measures describe wording. Retained responses require independent review for semantic acceptance. "
            "See metrics.json for per-family results, reviewer dimensions, errors and paired diagnostics. "
            "No output, score, prompt or feedback from this run may enter training.",
            "",
        ]
    )
    return "\n".join(lines)
