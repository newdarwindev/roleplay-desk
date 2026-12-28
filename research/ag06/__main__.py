"""CLI for the standalone AG06 evaluation."""

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from .bank import library_html, trials
from .budget import prepare
from .evaluation import evaluate, load_frozen, rescore
from .files import destination, digest, read_json, save, verify
from .intake import empty, freeze


def parser():
    root = argparse.ArgumentParser(description="AG06 · offline fictional English Q&A")
    sub = root.add_subparsers(dest="command", required=True)

    def action(name, help_text):
        p = sub.add_parser(name, help=help_text)
        p.add_argument(
            "--out", type=Path, required=True, help="new private directory outside Git"
        )
        return p

    p = action("freeze", "check storage and record intake, including exclusions")
    choice = p.add_mutually_exclusive_group(required=True)
    choice.add_argument("--input", type=Path, help="independently reviewed JSON")
    choice.add_argument(
        "--empty", metavar="EDITION", help="inventory with no case submissions"
    )
    p = action("library", "build a self-contained local question bank")
    choice = p.add_mutually_exclusive_group(required=True)
    choice.add_argument("--frozen", type=Path)
    choice.add_argument(
        "--example", action="store_true", help="unscored Desk starter walkthrough"
    )
    p = action("plan", "validate owner-approved provider subset, without sending")
    p.add_argument("--frozen", type=Path, required=True)
    p.add_argument("--approval", type=Path, required=True)
    p = action("run", "execute baselines and compare optional offline predictions")
    p.add_argument("--frozen", type=Path, required=True)
    p.add_argument("--local", type=Path, action="append", default=[])
    p.add_argument("--plan", type=Path)
    p.add_argument("--provider", type=Path, help="already-metered observations")
    p = action("score", "apply independent ratings to an unchanged run")
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--ratings", type=Path, action="append", required=True)
    sub.add_parser("verify", help="check the payload inventory").add_argument(
        "directory", type=Path
    )
    return root


def execute(args):
    if args.command == "verify":
        verify(args.directory)
        print("Payload checksums verified.")
        return
    inputs = (
        [
            value
            for key, value in vars(args).items()
            if key != "out" and isinstance(value, Path) and not value.is_dir()
        ]
        + getattr(args, "ratings", [])
        + getattr(args, "local", [])
    )
    with destination(args.out, inputs) as out:
        if args.command == "freeze":
            data = read_json(args.input) if args.input else empty(args.empty)
            manifest, receipt = freeze(data)
            save(out / "manifest.json", manifest)
            save(out / "intake.json", receipt)
            # Never export references or holdout answers to a candidate.
            requests = (
                [
                    dict(
                        trial=t["trial"],
                        request=t["request"],
                        request_sha256=digest(t["request"]),
                    )
                    for t in trials(manifest)
                ]
                if manifest["quality"]
                else []
            )
            save(out / "requests.json", requests)
            message = f"Frozen {receipt['accepted_unique']} unique cases. Digest {digest(manifest)}."
        elif args.command == "library":
            content = library_html(
                None if args.example else load_frozen(args.frozen)[0]
            )
            (out / "index.html").write_text(content, encoding="utf-8")
            message = "Local question bank saved. No responses recorded."
        elif args.command == "plan":
            manifest, _ = load_frozen(args.frozen)
            approval = read_json(args.approval)
            result = prepare(manifest, approval, datetime.now(timezone.utc))
            save(out / "approval.json", approval)
            save(out / "plan.json", result)
            message = f"Maximum exposure USD {result['max_usd']}. No requests sent."
        elif args.command == "run":
            manifest, receipt = load_frozen(args.frozen)
            metrics = evaluate(
                manifest, receipt, out, args.local, args.plan, args.provider
            )
            message = (
                "Offline report saved."
                if metrics["candidates"]
                else "Held. Empty comparison receipt saved."
            )
        else:
            metrics = rescore(args.run, out, args.ratings)
            message = f"Recorded {metrics['independent_ratings']} independent ratings."
    verify(args.out)
    print(message)


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        execute(args)
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        OverflowError,
        AttributeError,
    ) as exc:
        from .files import Invalid

        reason = (
            str(exc)
            if isinstance(exc, Invalid)
            else "Invalid input or inaccessible storage."
        )
        print("AG06 stopped. " + reason, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
