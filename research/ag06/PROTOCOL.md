# AG06 data and scoring contract

## Release boundary

Use a documented, independently authorized English fictional Q&A set. Review source ownership or licence, context, safety, answer correctness, paraphrase equivalence and family separation before submission. Do not paste an email, real interview, private profile, operational instruction, model response or credential into a release. The checks can enforce a record contract and flag common mistakes. They cannot prove human authorship, determine rights or settle semantic correctness.

The CLI accepts UTF-8 JSON with unique keys and finite numbers. Use plain text and opaque lowercase identifiers, starting with a letter or digit and followed by letters, digits, dots, hyphens or underscores, up to 64 characters in total. Keep supporting rights documents in the independent owner's custody. Their identifiers travel with the evaluation.

### Input object

| Key | Value |
| --- | --- |
| `schema` | `ag06-intake-v1` |
| `edition` | Immutable version identifier |
| `expected` | Object keyed by `question_bank`, `grounded_answer`, `replay`. Each value is an independently expected unique count or JSON null. Call budgets do not specify case counts. |
| `sources` | Object keyed by source identifier. Both prompt and reference sources must resolve. |
| `cases` | Array of submitted Q&A records. Empty is valid. |
| `quality` | Predeclared human assessment plan or null to hold comparison |
| `corpus` | Separate index of existing independent corpus releases, or an empty array. Metadata only. |

Each source declares `origin` (`human` or `licensed`), `revision`, `rights` and `approved_by` identifiers. `independent` and `local` must be true. `provider` is a separate boolean for external evaluation permission. A missing or invalid attestation keeps the row out. Both sources must allow provider use for an external trial.

The corpus index accepts only `source`, `rights`, `revision`, a nonempty array of `families` identifiers and a positive integer `rows`. It accepts no training content or review signals. Its source and family names are reserved against evaluation overlap. No local-model corpus is created or validated by this workflow.

### Case fields

| Required fields | Meaning |
| --- | --- |
| `id`, `scenario`, `family`, `revision` | Unique case ID, scenario, whole-family grouping and fixed edition of the scenario |
| `source`, `reference_source`, `reference_id` | Source registry keys and the existing independent reference ID |
| `split`, `cohort` | Use `library` for both fields on practice-only cards. Scored splits are `validation` or `holdout`, with one of the three evaluation cohorts. |
| `context`, `topic`, `difficulty` | Approved fictional context up to 2,000 characters, topic up to 100 characters and difficulty identifier |
| `question`, `answer` | Existing independent question up to 800 characters and answer up to 2,400 characters |
| `rubric` | One to eight distinct independently supplied criteria, each up to 320 characters |
| `language`, `fictional`, `safe`, `reference_complete` | Require `en`, true, true and true |
| `reviewer`, `decision`, `owner` | Reviewer identifier, `retained` and `approved` for admission. Distinguish `changed`, `scrapped`, `rejected` and pending decisions. |

Only replay accepts an optional `paraphrase` field. It must be a distinct, independently approved wording of the same question with the same answer and context. No automatic paraphrases or reference synthesis.

Rows with missing evidence are unknown. Explicitly discarded cases and conflicting duplicates are rejected. The exclusion receipt preserves an ordinal, input digest, owner state and reason codes without copying discarded text. A change requires a new edition. The published walkthrough and bundled technical bank cannot serve as independent evidence.

Before freezing, the checker quarantines both sides of repeated IDs, reference IDs, normalized questions and near-duplicate questions. It also detects shared family, scenario, source, reference source and repeated answers across splits. The near-duplicate screen uses word-bigram Jaccard similarity of at least 0.8 on texts of six or more words. This is a leakage screen, independent of the human quality floor. Review other possible overlap, including identity, time and paraphrase relationships, before release.

### Quality plan

The object records an independent `owner` identifier, `rubric` revision, one or two distinct `reviewers`, a `floor` in (0, 1], a noninferiority `margin` in [0, 1], positive integer `minimum_holdout` and a `candidates` object. Leave `candidates` empty for baseline-only runs. Supported optional keys are `smollm2-135m` and `smollm2-360m`, each mapped to an approved revision identifier. The revision must identify the exact weights, decoding setup and quantization in the independent owner's records. There is no default acceptance threshold.

## Request and response contract

The canonical digest is SHA-256 over compact, key-sorted JSON encoded as UTF-8, without ASCII escaping or a trailing newline. The file index instead hashes the exact stored bytes, including the newline. Use `research.ag06.files.digest` for object identities.

A question trial gets `task` equal to `question`, plus context, topic and difficulty. An answer trial also sees the question and sets `task` to `answer`. No candidate receives the answer, rubric or the hidden target question. The role labels alternate on first observations. Replay swaps the roles for the second session while preserving identical request text. A supplied paraphrase creates a third observation. IDs end with `/first`, `/repeat` or `/paraphrase`.

- The fixed baseline reads only approved practice cards. It selects a single question by topic and difficulty. For an answer, it requires the same context and question after case and whitespace normalization. It abstains on a miss or tie. A strict holdout may give this lookup no answer coverage.
- The extractive baseline ranks approved questions by context overlap within the same topic and difficulty. For answers it returns the single sentence in the supplied context with the highest positive word-set Jaccard overlap with the question, after a small fixed stop-word filter. It abstains on a tie or zero overlap. Overlap does not prove grounding.
- A local prediction file has `usage` equal to `evaluation-only`, the frozen `manifest_sha256`, `model`, `revision`, a non-sensitive `hardware` class or null, and `observations`. Each observation supplies `trial`, `request_sha256` from the request view, `status`, `text` and nonnegative `latency_ms`. Use `answered` with text or `abstained` / `failed` with null. Partial predictions remain partial.

Only the authorised evaluator can bind predictions to the manifest. For model comparisons, record both cold end-to-end time and warm throughput separately. Use identical approved inputs, model revision, quantization, batch size and decoding across hardware. Unknown hardware or energy stays unknown.

## Human scoring

Preserve the exact `blind.json` for the run. Its random IDs and ordering protect candidate identity. Each input contains the independent reference, rubric criteria, candidate response and required axes. Repeat panels may also show the first response. Distribute no model mapping, costs or timing with this file.

A ratings sheet contains `packet_sha256` from `run.json`, the declared `reviewer` ID and a `ratings` array. Each entry has a `blind_id`, a boolean human `accepted` decision, an `axes` object with exactly the requested boolean judgments, an `errors` array of distinct reason identifiers and nonnegative correction `minutes`. Rejections need a reason. Submit each rating once. Missing reviews remain visible.

Question axes cover coherence, topic, difficulty and answer leakage. Answer axes cover grounding, technical accuracy, fidelity and clarity. Replay adds human equivalence where a first response exists. The reviewer applies the independent rubric. No learned judge, word error rate or mechanical exact-match cutoff supplies a semantic decision.

### Reading the report

Only retained submissions are scored. The primary denominator is one first observation per verified holdout case. Acceptance requires all declared reviewers to agree to accept. Abstentions count against full eligible acceptance and have a separate count. Missing, failed, withheld or incompletely reviewed cases leave the aggregate acceptance unknown. Partial coverage, disagreements, individual axis votes, error tags and correction time remain visible. Constant marginals or fewer than two reviewers give undefined kappa.

The report separates normalized and byte-exact reference matches, repeat agreement, paraphrase agreement and conditional agreement for accepted pairs. Latency uses nearest-rank p50 and p95. The holdout point estimate and its descriptive Wilson 95% lower bound are compared separately with the preregistered floor after the minimum count and at least one completed review. They do not confer a release decision.

Paired differences use only jointly resolved primary cases. The interval resamples whole case families with replacement, 2,000 draws and seed 6. It is undefined for fewer than two families. The paired cost difference counts API cost only. Exact two-sided McNemar is reported only when each matched family contributes one case and a discordant pair exists. Check matched counts, within-family dependence and representativeness before interpreting these diagnostics. Cost per accepted outcome is undefined with no accepted outcomes or incomplete evidence.
