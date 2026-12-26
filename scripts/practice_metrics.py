"""Pure helpers for privacy-safe, practice-only training metrics."""

import unicodedata
from collections import deque
from datetime import datetime, time, timedelta, timezone, tzinfo

_MAX_TEXT_CHARS = 1_000_000
_MAX_TOKENS = 30_000
_MAX_INTERVALS = 100_000
_MAX_DAYS = 3_660
_MAX_VARIANT_FORMS = 256
_KINDS = {"interviewer", "candidate", "pause", "setup", "idle"}
UTC = timezone(timedelta(0))


def _tokens(value):
    """Return normalized word tokens; apostrophes inside words are equivalent."""
    if not isinstance(value, str) or len(value) > _MAX_TEXT_CHARS:
        raise ValueError("text must be a bounded string")
    text = unicodedata.normalize("NFKC", value).casefold()
    tokens = []
    current = []
    for i, char in enumerate(text):
        if char in ("'", "’", "ʼ"):
            if current and i + 1 < len(text) and text[i + 1].isalnum():
                current.append("'")
                continue
        elif char.isalnum() or (current and unicodedata.category(char).startswith("M")):
            current.append(char)
            continue
        if current:
            tokens.append("".join(current))
            current = []
    if current:
        tokens.append("".join(current))
    return tokens


def variant_pairs(variants):
    """Normalize only explicitly accepted alternatives for this target revision."""
    if variants is None:
        return []
    if not isinstance(variants, dict) or not variants:
        raise ValueError("Expected canonical phrases and lists of accepted forms")
    pairs = []
    for key, forms in variants.items():
        canonical = _tokens(key)
        if not canonical or not isinstance(forms, list) or not forms:
            raise ValueError("Each variant needs a canonical phrase and alternatives")
        for value in forms:
            accepted = _tokens(value)
            if not accepted:
                raise ValueError("Accepted forms cannot be blank")
            pairs.append((canonical, accepted))
            if len(pairs) > _MAX_VARIANT_FORMS:
                raise ValueError("Too many accepted forms")
    return pairs


def _align(reference, spoken, variants):
    """Word Levenshtein distance with optional zero-cost phrase transitions."""
    # Compare states lexicographically by (edits, -matches, substitutions).
    # This maximizes matched reference words for equally short alignments.
    # A variant can only match its exact canonical span. Keep the previous
    # row, or as many prior rows as the longest accepted reference span.
    work = len(reference) * len(spoken)
    complexity = 1 + sum(len(a) + len(b) for a, b in variants)
    if work > 5_000_000 or work * complexity > 20_000_000:
        raise ValueError("Alignment is too large")
    span = max((len(a) for a, _ in variants), default=1)
    rows = deque([[(j, 0, 0) for j in range(len(spoken) + 1)]], maxlen=span)
    for i, word in enumerate(reference, 1):
        alternatives = [
            (len(a), b)
            for a, b in variants
            if i >= len(a) and reference[i - len(a) : i] == a
        ]
        previous = rows[-1]
        row = [(i, 0, 0)]
        for j, heard in enumerate(spoken, 1):
            edits, matches, subs = previous[j - 1]
            match = word == heard
            deletion, insertion = previous[j], row[-1]
            best = min(
                (edits + (not match), matches - match, subs + (not match)),
                (deletion[0] + 1, deletion[1], deletion[2]),
                (insertion[0] + 1, insertion[1], insertion[2]),
            )
            for width, form in alternatives:
                start = j - len(form)
                if start >= 0 and spoken[start:j] == form:
                    edits, matches, subs = rows[-width][start]
                    best = min(best, (edits, matches - width, subs))
            row.append(best)
        rows.append(row)
    edits, matches, substitutions = rows[-1][-1]
    correct = -matches
    deletions = len(reference) - correct - substitutions
    insertions = edits - substitutions - deletions
    return correct, substitutions, deletions, insertions


def _unscored(exclusion):
    return {
        "ref_words": None,
        "correct": None,
        "substitutions": None,
        "deletions": None,
        "insertions": None,
        "accuracy": None,
        "wer": None,
        "scorable": False,
        "exclusion": exclusion,
    }


def score_words(
    reference, transcript, *, variants=None, reliable=True, kind="scripted"
):
    """Score a scripted response with deterministic word-level Levenshtein alignment.

    ``variants`` maps canonical reference phrases to explicitly accepted spoken
    phrases. Transcript content is consumed in memory only and is never returned.
    """
    if kind not in ("scripted", "free-form"):
        raise ValueError("kind must be 'scripted' or 'free-form'")
    if type(reliable) is not bool:
        raise ValueError("reliable must be a bool")
    if kind == "free-form":
        return _unscored("free_form")
    if reference is None or (isinstance(reference, str) and not reference.strip()):
        return _unscored("missing_reference")
    if transcript is None or (isinstance(transcript, str) and not transcript.strip()):
        return _unscored("missing_transcript")
    if not reliable:
        return _unscored("unreliable_transcript")
    ref = _tokens(reference)
    spoken = _tokens(transcript)
    if not ref:
        return _unscored("missing_reference")
    if not spoken:
        return _unscored("missing_transcript")
    if len(ref) > _MAX_TOKENS or len(spoken) > _MAX_TOKENS:
        raise ValueError("too many words to score")

    correct, substitutions, deletions, insertions = _align(
        ref, spoken, variant_pairs(variants)
    )
    n = len(ref)
    errors = substitutions + deletions + insertions
    return {
        "ref_words": n,
        "correct": correct,
        "substitutions": substitutions,
        "deletions": deletions,
        "insertions": insertions,
        "accuracy": correct / n,
        "wer": errors / n,
        "scorable": True,
        "exclusion": None,
    }


def _aware_utc(value):
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware datetimes")
    try:
        if value.utcoffset() is None:
            raise ValueError("timestamps must be timezone-aware datetimes")
        return value.astimezone(UTC)
    except (OverflowError, TypeError, ValueError) as exc:
        raise ValueError("invalid timestamp") from exc


def _union(intervals):
    merged = []
    for start, stop in sorted(intervals):
        if not merged or start > merged[-1][1]:
            merged.append([start, stop])
        elif stop > merged[-1][1]:
            merged[-1][1] = stop
    return [(start, stop) for start, stop in merged]


def _subtract(base, excluded):
    result = []
    exclusion_index = 0
    for start, stop in base:
        cursor = start
        while (
            exclusion_index < len(excluded) and excluded[exclusion_index][1] <= cursor
        ):
            exclusion_index += 1
        index = exclusion_index
        while index < len(excluded):
            left, right = excluded[index]
            if left >= stop:
                break
            if left > cursor:
                result.append((cursor, min(left, stop)))
            cursor = max(cursor, right)
            if cursor >= stop:
                break
            index += 1
        if cursor < stop:
            result.append((cursor, stop))
    return result


def _seconds(intervals, start, stop):
    total = 0.0
    for left, right in intervals:
        lo, hi = max(left, start), min(right, stop)
        if hi > lo:
            total += (hi - lo).total_seconds()
    return total


def _activity(start_utc, stop_utc, intervals):
    by_kind = {kind: [] for kind in _KINDS}
    for item in intervals:
        if not isinstance(item, (list, tuple)) or len(item) != 3:
            raise ValueError("each interval must be a (kind, start, stop) tuple")
        kind, raw_start, raw_stop = item
        if kind not in _KINDS:
            raise ValueError("unknown interval kind")
        left, right = _aware_utc(raw_start), _aware_utc(raw_stop)
        if right < left:
            raise ValueError("interval stop precedes start")
        left, right = max(left, start_utc), min(right, stop_utc)
        if right > left:
            by_kind[kind].append((left, right))
    excluded = _union(by_kind["pause"] + by_kind["setup"] + by_kind["idle"])
    active = _subtract(_union(by_kind["interviewer"] + by_kind["candidate"]), excluded)
    speaking = _subtract(_union(by_kind["candidate"]), excluded)
    return active, speaking


def combined_activity(day, zone, sessions):
    """Combine overlapping sessions only after applying each session's exclusions."""
    start = datetime.combine(day, time.min, tzinfo=zone).astimezone(UTC)
    stop = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone).astimezone(
        UTC
    )
    active, speaking = [], []
    for first, last, intervals in sessions:
        practiced, spoken = _activity(first, last, intervals)
        active.extend(practiced)
        speaking.extend(spoken)
    return _seconds(_union(active), start, stop), _seconds(
        _union(speaking), start, stop
    )


def session_days(start, stop, intervals, timezone):
    """Return local-day elapsed, active, and candidate-speaking seconds.

    Active is the union of interviewer and candidate intervals minus pause,
    setup, and idle intervals. All spans are clipped to the session.
    """
    start_utc, stop_utc = _aware_utc(start), _aware_utc(stop)
    if stop_utc < start_utc:
        raise ValueError("session stop precedes start")
    if not isinstance(timezone, tzinfo):
        raise TypeError("timezone must be a tzinfo object")
    if not isinstance(intervals, (list, tuple)) or len(intervals) > _MAX_INTERVALS:
        raise ValueError("intervals must be a bounded list or tuple")
    elapsed = stop_utc - start_utc
    if elapsed > timedelta(days=_MAX_DAYS + 2):
        raise ValueError("session spans too many days")
    active, speaking = _activity(start_utc, stop_utc, intervals)

    first_day = start_utc.astimezone(timezone).date()
    last_day = stop_utc.astimezone(timezone).date()
    if stop_utc == start_utc:
        return {}
    result = {}
    day = first_day
    while day <= last_day:
        next_day = day + timedelta(days=1)
        local_midnight = datetime.combine(next_day, time.min, tzinfo=timezone)
        day_stop = min(stop_utc, local_midnight.astimezone(UTC))
        local_start = datetime.combine(day, time.min, tzinfo=timezone).astimezone(UTC)
        day_start = max(start_utc, local_start)
        if day_stop > day_start:
            result[day.isoformat()] = {
                "elapsed_seconds": (day_stop - day_start).total_seconds(),
                "active_seconds": _seconds(active, day_start, day_stop),
                "speaking_seconds": _seconds(speaking, day_start, day_stop),
            }
        day = next_day
    if len(result) > _MAX_DAYS:
        raise ValueError("session spans too many local days")
    return result
