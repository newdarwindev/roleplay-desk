"""Bounded private input, canonical JSON and write-once evidence directories."""

import hashlib
import json
import math
import re
import shutil
import tempfile
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIB = 1024**2
AUTHORIZED_USD = Decimal("4.53")
MAX_CALLS = int(AUTHORIZED_USD // Decimal("0.000345"))
# Records + checkpoint, index and retained artifacts. Allow for the larger
# of a full comparison or expansion of a large, approved input packet.
BASE_BYTES = MAX_CALLS * (32 + 4 + 4 + 32) * 1024 + 128 * MIB
FLOOR = 1024 * MIB
USAGE = "evaluation-only"
LABEL = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")


class Invalid(ValueError):
    """An error that is safe to print. Never include raw input."""


def require(condition, reason):
    if not condition:
        raise Invalid(reason)


def label(value):
    return isinstance(value, str) and LABEL.fullmatch(value) is not None


def integer(value, low=0, high=10**9):
    return type(value) is int and low <= value <= high


def number(value, low=0, high=10**9):
    return type(value) in (float, int) and low <= value <= high and math.isfinite(value)


def fields(value, required, optional=""):
    keys = set(required.split())
    require(
        isinstance(value, dict)
        and keys <= value.keys() <= keys.union(optional.split()),
        "Missing or unexpected fields.",
    )


def encode(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def unique(pairs):
    result = {}
    for name, value in pairs:
        require(name not in result, "Repeated JSON field.")
        result[name] = value
    return result


def invalid_number(_):
    raise Invalid("Non-finite number.")


def read_json(path, limit=128 * MIB):
    require(path.is_file() and not path.is_symlink(), "Expected a regular input file.")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit, "Input exceeds byte limit.")
    try:
        value = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=unique,
            parse_constant=invalid_number,
        )
        encode(value)  # Also reject overflow and unpaired surrogate escapes.
        return value
    except (ValueError, RecursionError) as exc:
        raise Invalid("Invalid UTF-8 JSON.") from exc


def save(path, value):
    with path.open("xb") as stream:
        stream.write(encode(value) + b"\n")


def storage(directory, input_bytes=0):
    """Reserve 25% in the budget plus a separate free-space floor."""
    size = max(BASE_BYTES, 12 * input_bytes + 128 * MIB)
    reserve = (size + 3) // 4
    free = shutil.disk_usage(directory).free
    require(free >= size + reserve + FLOOR, "Insufficient storage. Stop before intake.")
    return dict(
        free_bytes=free, projected_bytes=size, reserve_bytes=reserve, floor_bytes=FLOOR
    )


@contextmanager
def destination(path, inputs=()):
    """Use an owner-private sibling staging directory on the intended volume."""
    path = Path(path)
    parent = path.parent.resolve(strict=True)
    require(
        parent != ROOT and ROOT not in parent.parents,
        "Keep all evidence outside the checkout.",
    )
    require(not path.exists() and not path.is_symlink(), "Use a new output directory.")
    # Stat only. No input text is read before this check.
    before = storage(parent, sum(p.stat().st_size for p in inputs if p))
    stage = Path(tempfile.mkdtemp(prefix=".ag06-", dir=parent))
    try:
        yield stage
        sizes = {}
        for item in sorted(stage.iterdir()):
            item.chmod(0o600)
            st = item.stat()
            sizes[item.name] = {
                "bytes": st.st_size,
                "allocated": st.st_blocks * 512,
                "sha256": hashlib.sha256(item.read_bytes()).hexdigest(),
            }
        remaining = shutil.disk_usage(parent).free
        require(
            remaining >= before["reserve_bytes"] + FLOOR,
            "Storage reserve exhausted. No result published.",
        )
        save(
            stage / "files.json",
            dict(before=before, free_after_payload=remaining, payload=sizes),
        )
        (stage / "files.json").chmod(0o600)
        require(not path.exists() and not path.is_symlink(), "Output already exists.")
        stage.rename(path)
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def verify(path):
    """Check all recorded payloads, including private predictions and review forms."""
    index = read_json(path / "files.json", MIB)
    fields(index, "before free_after_payload payload")
    files = index["payload"]
    require(
        isinstance(files, dict)
        and set(files) == {p.name for p in path.iterdir()} - {"files.json"},
        "Evidence inventory mismatch.",
    )
    for name, entry in files.items():
        fields(entry, "bytes allocated sha256")
        item = path / name
        require(
            item.is_file()
            and not item.is_symlink()
            and item.stat().st_size == entry["bytes"]
            and hashlib.sha256(item.read_bytes()).hexdigest() == entry["sha256"],
            "Evidence checksum mismatch.",
        )
