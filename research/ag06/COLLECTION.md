# AG06 comparison accounting

Use a separately authorized, fixed batch of independently released fictional text. The package validates a plan, journals exposure and scores metered results offline. It contains no API client, key lookup, live control, automatic retry, deployment or training path.

## Limits

The current **cumulative AG06 limit is USD 4.53** inside a USD 85 working portfolio and USD 100 absolute portfolio ceiling. USD 6 is the R1 lane ceiling. The lower cumulative authorization applies. Include prior spend, open exposure and worst-case retries. Other allocations are unavailable. There is no call target.

| Comparator | Effort | Input / total output limit | Base attempts by question / answer / replay | Maximum USD per attempt |
| --- | --- | ---: | ---: | ---: |
| `gpt-6-luna` | none or low | 1,200 / 450 | 422 / 369 / 265 | 0.000345 |
| `gpt-6.2-sol` | low or medium | 1,600 / 650 | 9 / 8 / 7 | 0.009700 |
| `gpt-6.3-astra` | low or medium | 2,200 / 900 | 1 / 1 / 2 | 0.053600 |

Under the R1 short-context standard-tier assumptions the base costs USD 0.811520. Adding 10,000 Luna attempts gives USD 4.261520, rounded in R1 to USD 4.26. The revised limit allows only Luna to expand. Premium entries must follow a Luna comparison of the same trial and identify the predeclared quality question. Check current price and meter support independently before use. Reasoning is part of billed output. A plan does not establish available credit, elapsed capacity or an actual charge.

## Preflight

Use a private approval object and the previously frozen release.

```sh
python3 -m research.ag06 plan --frozen "$AG06_OUT/edition" --approval "$AG06_APPROVAL" --out "$AG06_OUT/plan"
```

The object contains the following fields.

| Fields | Required evidence |
| --- | --- |
| `manifest_sha256`, `owner`, `run` | Approved frozen digest, opaque owner reference and unique lowercase run slug of at most 48 letters, digits or hyphens |
| `available_usd`, `prior_usd` | Exact decimal strings. Remaining available allocation and all earlier AG06 spend plus unresolved exposure. Do not double-count settled and reserved amounts. |
| `prior_attempts` | Required with prior spend or commitments. Each entry has `model`, `cohort`, the plan's `request_sha256` and `attempts` including retry reservations. Include prior zero-cost requests too. |
| `expires_at` | Independently verified exact UTC timestamp ending in Z. Never infer the expiry hour. |
| `elapsed_limit_s`, `seconds_per_attempt`, `rpm`, `tpm` | Positive integer time bound, conservative per-attempt duration and verified request and token limits |
| `confirmed` | Object with all of `terms`, `eligibility`, `funds`, `scope`, `capacity`, `prices`, `standard_text_only`, `coordinator_allocation`, `coverage`, `authorization`, `expiry` explicitly true against evidence |
| `jobs` | Ordered, useful subset. Each has `trial`, exact `model`, `effort`, and `retries` of 0 or 1. A premium job also requires `quality_question`. |

The run plan records UTC boundaries, request digests, token limits, minimum intervals and the full worst-case amount. A dated model identifier may end in `-YYYY-MM-DD`. Predeclare one exact returned identifier and effort per comparator. Model or effort drift, duplicate requests, unauthorized sources, a repeat without a first observation, budget excess, a closed time window or an unresolved gate stops planning. The coordinator serializes cumulative commitments across batches. A local file cannot verify a real balance or prevent someone from withholding previous commitments.

## Journal and reconciliation

The private owner runner can use `research.ag06.collection.Collection` with a mode-0700 directory, the frozen manifest, the matching approval object and its plan. Keep that directory on the approved volume outside the checkout. Use one shared journal directory for the lane and one unique slug per run. Synchronous SQLite transactions bind each plan digest and reserve its worst-case amount. Use `commitments()` for the next approval’s `prior_usd` and `prior_attempts`. A newer plan supersedes older claims. Unreconciled attempts block new plans. Preserve the full reservation until independent reconciliation. Check the current capacity before the first attempt, after the first measured result and before expanding. Preserve earlier releases and indexes separately.

1. Call `claim()` only for the next useful, still-authorized request. It checks storage, time and the preceding readback, then persists the claim before returning the job. Keep request metadata local. Only the approved request view can be considered for an external comparison.
2. The owner runner handles any approved standard text transport outside this package. Keep all credentials and raw provider identifiers out of files, logs and arguments. Enforce the plan's input and total output limits before spending. No tools or private payloads.
3. For a successful response call `record(ordinal, model, status, text=..., receipt=..., tokens=...)`. Supply the SHA-256 hex digest of the unique response ID, the exact returned model, and integer `input`, `cached`, `output` counts. Input includes cached tokens. Output includes reasoning. Use `answered` or `abstained` with null text for the latter. A failed content screen drops the text and requires reconciliation before stopping.
4. Submit only `pending()` as one JSON object on the authorized worker 6 meter's standard input. Its fields are `worker`, `run`, `receipt`, `model`, `input`, `cached` and `output`. Pass the returned observation to `acknowledge()` before any further claim. It checks the evaluation environment, session, trace and observation identities, exact token split, synthetic flag and modeled cost. The external meter is responsible for reading the real observation back from Langfuse.
5. On interruption reopen the same journal. A pending submission can only replay the identical receipt. An unknown in-flight request blocks another claim. Record a known `failed`, `timeout` or `rate-limit` status without payloads, stop spending and retain the reservation for reconciliation. Never repeat inference to repair a trace. Never meter tests or silently continue after a mismatch.
6. Save `export()` as private JSON after reconciliation. Its ordered prefix is suitable for the offline command below. If settled charges arrive separately, retain the original ledger and make a separate reconciled edition.

```sh
python3 -m research.ag06 run --frozen "$AG06_OUT/edition" --plan "$AG06_OUT/plan" --provider "$AG06_OBSERVATIONS" --out "$AG06_OUT/comparison"
```

A manual offline import has `plan_sha256` and ordered `observations`. Each observation records `trial`, `model`, `status`, `started_at` and `ended_at` in UTC. Successful observations also carry `text`, `receipt`, `tokens`, `meter` and optionally `settled_usd` as an exact decimal string. The meter record must retain `session`, `trace`, `observation`, `environment`, `usage`, `langfuse_usd` and `synthetic`. The usage split is uncached input, output and nonzero `input_cached_tokens`. A missing or inconsistent record is a stop condition. Imported files require trusted custody. A format check cannot authenticate a meter service.

Keep the full-rate token estimate, Langfuse modeled cost, independently settled amount and remaining credit distinct. Unknown settlement stays null. Keep local compute and human review cost outside token totals. An issued plan bounds a single run. Reconcile paid and unresolved entries before planning another subset.
