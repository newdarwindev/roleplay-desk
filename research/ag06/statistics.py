"""Descriptive intervals and paired diagnostics. No automatic model selection."""

import math
import random
from collections import defaultdict


def ratio(n, d):
    return n / d if d else None


def percentile(values, p):
    """Nearest rank, including for a single observation."""
    ordered = sorted(values)
    return ordered[math.ceil(p * len(ordered)) - 1] if ordered else None


def wilson(hits, n):
    if not n:
        return None
    z = 1.959963984540054
    p = hits / n
    middle = p + z * z / (2 * n)
    delta = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    scale = 1 + z * z / n
    return [max(0.0, (middle - delta) / scale), min(1.0, (middle + delta) / scale)]


def kappa(pairs):
    """Binary Cohen's kappa, null for no pairs or constant marginals."""
    n = len(pairs)
    if not n:
        return None
    a, b = map(sum, zip(*pairs))
    chance = a * b + (n - a) * (n - b)
    return ratio(n * sum(x == y for x, y in pairs) - chance, n * n - chance)


def mcnemar(wins, losses):
    """Two-sided exact conditional binomial test, no continuity approximation."""
    n = wins + losses
    if not n:
        return None
    term = cumulative = 1
    for i in range(1, min(wins, losses) + 1):
        term = term * (n - i + 1) // i
        cumulative += term
    return min(1.0, (2 * cumulative) / (1 << n))


def paired(rows, margin):
    """One primary observation per case, resampling whole held-out families."""
    if not rows:
        return None
    groups = defaultdict(list)
    wins = losses = 0
    for family, delta, cost in rows:
        groups[family].append((delta, cost))
        wins += int(delta > 0)
        losses += int(delta < 0)
    total = len(rows)
    clusters = [
        (len(g), sum(x for x, _ in g), math.fsum(y for _, y in g))
        for _, g in sorted(groups.items())
    ]
    accuracy_ci = cost_ci = None
    if len(clusters) >= 2:
        rng = random.Random(6)
        acc, charges = [], []
        for _ in range(2000):
            sample = rng.choices(clusters, k=len(clusters))
            ns, diffs, costs = zip(*sample)
            count = sum(ns)
            acc.append(sum(diffs) / count)
            charges.append(math.fsum(costs) / count)
        accuracy_ci, cost_ci = (
            [percentile(data, 0.025), percentile(data, 0.975)]
            for data in (acc, charges)
        )
    return dict(
        paired_cases=total,
        families=len(groups),
        wins=wins,
        losses=losses,
        delta_acceptance=(wins - losses) / total,
        family_bootstrap_95=accuracy_ci,
        delta_mean_api_usd=math.fsum(y for _, _, y in rows) / total,
        cost_family_bootstrap_95=cost_ci,
        within_margin=accuracy_ci[0] >= -margin if accuracy_ci else None,
        mcnemar_exact_p=mcnemar(wins, losses) if total == len(groups) else None,
    )
