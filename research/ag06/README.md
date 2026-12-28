# AG06 · Fictional mock interviews

Use the question bank to practise a technical explanation with a partner. Read the prompt, answer aloud, then open the reference and check the reasoning. Swap the two fictional roles between scenarios. Everything runs locally. The page needs no server, microphone, recording, credentials or model.

[Current intake and results](RESULTS.md) · [Data and scoring contract](PROTOCOL.md) · [Cost and collection contract](COLLECTION.md)

## Try it

Run from the Roleplay Desk repository root with Python 3.9 or later. The commands below use the standard library and the project's existing scenario reader. Each output directory must be new and outside the checkout. Choose a parent on a volume approved for local evidence.

```sh
umask 077
AG06_OUT="$(mktemp -d)"
python3 -m research.ag06 library --example --out "$AG06_OUT/walkthrough"
printf '%s\n' "$AG06_OUT/walkthrough/index.html"
```

Open the printed file in a browser. The walkthrough uses the bundled fictional AI System Design starter, with four main prompts and eight follow-ups. Press Tab to reach the role switch and answer disclosures. Space switches the roles. Enter opens a reference. The page has no JavaScript, network dependencies or saved interactions. This example is excluded from evaluation.

## Reproduce the submitted intake

```sh
python3 -m research.ag06 freeze --empty ag06-r1-20261228 --out "$AG06_OUT/frozen"
python3 -m research.ag06 library --frozen "$AG06_OUT/frozen" --out "$AG06_OUT/library"
python3 -m research.ag06 run --frozen "$AG06_OUT/frozen" --out "$AG06_OUT/results"
python3 -m research.ag06 verify "$AG06_OUT/frozen"
python3 -m research.ag06 verify "$AG06_OUT/results"
cat "$AG06_OUT/results/report.md"
```

A held result is expected. The run records zero submitted cases and the separate inventory of 112 existing turns without independent release evidence. The verified bank is empty. It makes no inference, model-quality or savings claim.

## Evaluate an independently released subset

An independent owner can supply even one approved fictional English case and its existing reference, rights and review plan. Start with the first useful subset. Each new release gets a new edition. Keep the input, outputs and human review forms outside Git.

```sh
python3 -m research.ag06 freeze --input "$AG06_INPUT" --out "$AG06_OUT/edition"
python3 -m research.ag06 library --frozen "$AG06_OUT/edition" --out "$AG06_OUT/cards"
python3 -m research.ag06 run --frozen "$AG06_OUT/edition" --out "$AG06_OUT/local"
```

1. Check `intake.json` for exclusions, missing cohorts, unique cases and family splits. Compare the frozen digest with the independently approved release. A missing quality plan holds comparisons.
2. Give an approved local answer candidate only the request views from `requests.json`. Keep the reference-bearing manifest private. Use `--local` once per predeclared candidate to import its predictions alongside the fixed and extractive baselines. Model research, downloading weights and training are outside this package.
3. For a predeclared external comparison, validate the allocation and import an already metered prefix as described in [Collection](COLLECTION.md). No command in this package makes a provider call.
4. Give each independent reviewer only `blind.json`, their own blank worksheet and the versioned rubric. Complete a copy of the worksheet outside the immutable run directory. Once the signed ratings are available, score the unchanged run. Repeat `--ratings` for a second declared reviewer.

```sh
python3 -m research.ag06 score --run "$AG06_OUT/local" --ratings "$AG06_RATINGS" --out "$AG06_OUT/reviewed"
python3 -m research.ag06 verify "$AG06_OUT/reviewed"
cat "$AG06_OUT/reviewed/report.md"
```

## Evidence to retain privately

| File | Purpose |
| --- | --- |
| `manifest.json`, `intake.json` | Approved cases, reference provenance, split, frozen digest, exclusions and counts |
| `requests.json` | Local candidate inputs without answer keys or rubric |
| `run.json`, `trials.json` | Runtime, platform, case and repeat IDs, role order and missing cohorts |
| `responses.json`, `blind.json` | Private responses and separately shuffled reviewer packet |
| `blank-review-*.json` | Empty human worksheets when responses are available. Null fields cannot count as ratings. |
| `costs.json` | Attempt counts, token usage, verified meter observations and settlement status |
| `reviews.json`, `metrics.json`, `report.md` | Submitted ratings, uncertainty, error counts, pairing and readable results |
| `files.json` | Free-space checks, logical and allocated bytes, and SHA-256 of each payload |

The evidence directories are write-once through the CLI. The index detects accidental changes. It cannot authenticate an author or replace trusted custody of the original release. Never turn prompts, comparator outputs, scores, feedback or reviewer rankings from this harness into training signals. No real assessments, employer material, mail, user history, remote control or app integration are in scope.

## Check the software

```sh
python3 -m unittest discover -s research/ag06/tests -p 'test_*.py' -v
```

The optional browser test uses the same Playwright and Chrome setup as the existing practice checks. It runs offline in a temporary profile.

```sh
python3 -m research.ag06.tests.browser
```

Software fixtures come from the project's existing tests. The test suite enables a separate source type only within its own process. The normal CLI refuses it. No test requires an API, a meter, a live service or a credential.
