"""One reversible text change per key. Planning is local and has no I/O side effects."""

import json
import re
import sys
from collections import deque
from difflib import SequenceMatcher

# Preserve every byte of whitespace. Keep common operators together, and split
# punctuation separately so edits inside a call leave its arguments alone.
TOKEN = re.compile(r"\s+|\w+|==|!=|<=|>=|->|=>|:=|\*\*|//|&&|\|\||[^\w\s]")


def valid(text):
    return (
        isinstance(text, str)
        and len(text) <= 8000
        and all(c.isprintable() or c in "\t\n\r" for c in text)
    )


def changes(original, target, *, utf16=False, slips=True):
    """Use offsets in the current document, not in the original or the final text."""
    if not valid(original) or not valid(target) or not target.strip():
        raise ValueError("Invalid snippet")

    def units(s):
        return len(s.encode("utf-16-le")) // 2 if utf16 else len(s)

    old, new = TOKEN.findall(original), TOKEN.findall(target)
    # SequenceMatcher's default popularity heuristic bounds repeated punctuation.
    matches = SequenceMatcher(None, old, new)
    pos = 0
    words = 0
    for kind, a, b, c, d in matches.get_opcodes():
        if kind == "equal":
            pos += units("".join(new[c:d]))
            continue
        deleted = deque(old[a:b])
        inserted = deque(new[c:d])
        while deleted or inserted:
            before, after = "", ""
            for source in (deleted, inserted):
                if not source:
                    continue
                piece = source.popleft()
                if piece.isspace() and source:
                    piece += source.popleft()
                if source is deleted:
                    before = piece
                else:
                    after = piece
            # An occasional adjacent transposition stays visible until a second
            # deliberate press. Never send a return key or a simulated keystroke.
            token = after.lstrip()
            if token and token[0].isalnum():
                words += 1
            # Use only letters for the swapped pair, including the last word
            # of a snake_case name such as new_fields in the longer practice.
            tail = token.rsplit("_", 1)[-1]
            if slips and len(tail) >= 4 and tail.isalpha() and words >= 3:
                middle = len(after) - 3
                if after[middle] != after[middle + 1]:
                    slip = (
                        after[:middle]
                        + after[middle : middle + 2][::-1]
                        + after[middle + 2 :]
                    )
                    yield [pos, units(before), slip, "typo"]
                    yield [
                        pos + units(after[:middle]),
                        units(after[middle : middle + 2]),
                        after[middle : middle + 2],
                        "repair",
                    ]
                    words = -7
                    pos += units(after)
                    continue
            yield [pos, units(before), after, "edit" if before else "word"]
            pos += units(after)


if __name__ == "__main__":
    source, goal, slips = json.load(sys.stdin)
    json.dump(list(changes(source, goal, utf16=True, slips=slips)), sys.stdout)
