# Local practice reports

Use this workflow for a daily PDF or a review of completed practice. It never starts a recording, connects to Strix, scans the recordings folder, verifies delivery or posts a report. Real and manual interviews are ineligible. Keep the report and history local. Share a particular report only with separate owner approval.

## Rehearse an interview

Open **Desk → Open practice library** while idle. Select the fictional system-design mock or use **Create interview**. Candidate rehearsal shows answer outlines. Interviewer mode holds the answer back until review. Whiteboard sketches are temporary. The local catalog at `Practice/scenarios.sqlite3` saves new interviews, suggestions and revisions.

Enable **Review for a daily PDF** before starting to track practice time. Mark the start and end of each speaker's intervals. Review the timing and retained questions in the recap. Saving adds the session to the local reporting history. Free-form answers have no word score. For question-specific ratings, start with `scripts/desk practice --open --question-ratings`. A self-check by itself stays out of the report.

Use **Send to review** on a saved change or open **Saved requests** for its date. In **Review queue**, compare proposed changes, approve a new version, reject or merge a duplicate. Refresh the daily PDF after a decision. Earlier versions remain available in **Progress**, along with seven days of timing and topics to revisit.

## Time a practice session

1. From a Mac checkout, run `scripts/report-deps.sh` once, then `scripts/desk report session --open`. The app built from this source includes the dependencies in `Contents/Resources`. Keep the printed loopback URL private. Choose a prompt and select **Start practice**.
2. Select **Time interviewer** during the prompt and **Time my answer** while speaking. Switching closes the other interval. Press the active button to stop. Pausing stops the current speaker and excludes the pause. Resume and start timing again. Leave the timer off during setup, reading or idle time.
3. Select **Review question**. Keep or discard it, or record a request to change wording, change difficulty, ask a follow-up or remove the question. Include a brief reason. Discarding without a request does not count as a requested change. Requests preserve the original question bank. Use a separate reviewed record for a longer chain of revisions.
4. Add another question or choose **Review session**. Check the intervals in seconds. For each timed, retained answer, optionally enter a transcript you verified against the spoken line. Review it and the displayed reference before checking the box. Leave the field empty if you have no reliable transcript. The timer uses no microphone or speech recognition.
5. Check the final confirmation and choose **Save and create daily PDF**, then **Open daily PDF**. Edits reset the confirmation. Closing the tab without saving drops the review. Stop the server with Control+C. It also exits after two hours without a request.

Sessions spanning midnight appear on both dates. The button opens the last date of practice. Use the daily command for an earlier date. The timer cannot issue a recording, delivery or microphone receipt.

The PDF labels a proposed edit **Requested** and shows the original revision. **Revised** identifies a recorded change to a new revision. Re-exporting a date with an older request label preserves the earlier PDF and creates a new report revision.

If a local review has already saved a decision in the day's report, later exports keep it with the same request. The reporting command reads the last saved decision from this history. Refresh the report in the review app first to include a newer decision. A corrected session gets a new input ID, so its requests require a fresh review.

## Review a completed take

Run from the source checkout or the app's `Contents/Resources`. The app build includes the PDF libraries. A source checkout needs `scripts/report-deps.sh` once for PDF export. The script installs binary wheels in `build/report-deps` for the Mac's system Python. For tests in another Python environment, also run `scripts/report-deps.sh build/report-deps "$(command -v python3)"` in that environment. Draft timing uses the Mac's FFmpeg and FFprobe.

1. Select the exact completed short or two-question practice session and confirm permission for a local review. Use the IANA time zone in effect during capture. Save the draft outside the checkout.

   ```sh
   umask 077
   review_dir="$(mktemp -d)"
   scripts/desk report draft SESSION --timezone Asia/Tbilisi > "$review_dir/review.json"
   ```

2. Review the draft with the owner. It contains IDs, timing suggestions and blank decisions. Desk checks the named session's `check.json` for a matching practice ID, mode and completed capture. It examines only the original's separate system and microphone tracks for timing. FFmpeg marks sound above -35 dB with silence gaps of at least 0.1 seconds. Background noise, playback spill and gaps within one reply can affect detection. Verify each interval and attempt start against playback. Remove unrelated sound and add any `setup`, `pause` or `idle` intervals. Check the date and offset, especially during a repeated daylight-saving hour. Set `timing_reviewed` to `true` only after checking the times.

3. Give each question an explicit `disposition` of `keep`, `revise` or `scrap`. Record only changes the owner requested. For a short check, verify the target answer for the bank ID and set the revision's `reviewed` flag. Mark the attempt `reliable` only after confirming the recognition. Desk reads the final microphone reply locally during import only for a retained, reviewed, reliable answer with no supplied transcript. If you verified a corrected transcript against playback, put it in the attempt’s `transcript` field. Never infer reliability from a passed check or the recognition latency. The two longer replies are free-form, even when code was submitted.

4. Import the approved review and generate the PDF. Omit the date for today in the history's time zone. Add `--json` to the daily command for machine-readable totals and the PDF path.

   ```sh
   scripts/desk report import < "$review_dir/review.json"
   scripts/desk report daily 2026-12-26
   ```

The default directory is `~/Library/Application Support/Roleplay Desk/Practice/Reports/`. It holds `practice.sqlite3` and private, numbered PDFs. Supply `--directory PATH` **before** the subcommand for a separate history. Use a private directory with mode 0700. The first import fixes the time zone. To create a report before importing any sessions, supply `daily YYYY-MM-DD --timezone ZONE`.

## Record a practice session directly

The import command reads a JSON object or an array from standard input. Use mode `practice` only for independently reviewed practice events. A Desk recording ID always requires its own matching practice receipt. Leave profiles, résumé material, raw media and delivery details out of the input. The following example is fictional.

```json
{
  "mode": "practice",
  "session_id": "rehearsal-01",
  "scenario_id": "service-design",
  "timezone": "Asia/Tbilisi",
  "started_at": "2026-12-26T11:00:00+04:00",
  "stopped_at": "2026-12-26T11:02:00+04:00",
  "timing_reviewed": true,
  "intervals": [
    ["interviewer", 0, 20], ["candidate", 15, 55], ["pause", 25, 30],
    ["interviewer", 65, 78], ["candidate", 80, 110]
  ],
  "questions": [{
    "question_id": "cache",
    "disposition": "revise",
    "revisions": [
      {"revision_id": "v1", "kind": "scripted", "source_ref": "lesson/cache/1",
       "reviewed": true, "reference": "Cache frequent lookups."},
      {"revision_id": "v2", "kind": "scripted", "source_ref": "lesson/cache/2",
       "reviewed": true, "reference": "Cache two frequent lookups.",
       "variants": {"two": ["2"]}}
    ],
    "attempts": [
      {"attempt_id": "a1", "revision_id": "v1", "at": 15,
       "reliable": true, "transcript": "Cache lookups."},
      {"attempt_id": "a2", "revision_id": "v2", "at": 80,
       "reliable": true, "transcript": "Cache 2 frequent lookups."}
    ],
    "changes": [
      {"event_id": "edit1", "at": 60, "kind": "wording",
       "old_revision": "v1", "new_revision": "v2", "reason": "Specify the number of lookups."}
    ]
  }]
}
```

- Use ISO timestamps with UTC offsets. All interval ends are exclusive. Interval boundaries and event `at` values are seconds from session start. Session duration must be positive and at most seven days. Questions may include an `at` offset for first presentation. Otherwise the earliest recorded event or attempt establishes the date.
- Use stable IDs of up to 64 letters, digits, periods, underscores or hyphens, starting with a letter or digit. Question, attempt and change IDs are unique within a session. Revision IDs are unique within their question. Use a brief, non-sensitive source identifier in `source_ref`.
- A `wording`, `difficulty` or `follow_up` request links the current revision to a new revision. Use one continuous chronological chain and point each attempt at the revision current at that instant. For an explicit request to remove a question use `kind` and `disposition` of `scrap` with `new_revision` set to JSON `null`. A discard without a requested change needs only the question disposition. The report shows change reasons, so keep each reason non-sensitive and within 240 characters.
- Scripted replies require a reviewed reference and reliable transcript. Optional `confidence` is a value from 0 to 1. For a `free-form` revision omit the script. An agreed `rubric_version` permits a manually reviewed attempt `rubric_result` of `met`, `partial` or `unmet`. Desk never assigns a content score.
- Reimporting an identical record has no effect. Conflicting IDs or invalid records reject the whole batch. To correct a session, resubmit the complete review with a top-level `"correction": {"replaces": 1, "reason": "Verified the transcript against playback"}`, naming the current session revision. Regenerate affected dates, including later dates whose seven-day charts include the correction. Previous reports and input revisions remain intact.

## Read the measurements

Elapsed time sums session durations from start to stop. Active practice combines interviewer and candidate intervals, counts overlaps once even across sessions and excludes setup, pauses and idle time within each session. Speaking time counts only the candidate during active practice. Desk splits time at local midnights. A question counts once per session on each day it is used. Scrapping the question excludes all its attempts while preserving practice time.

Word alignment uses Unicode normalization, case folding, punctuation and whitespace boundaries, and explicit accepted phrases. It minimizes word edits and breaks ties by maximizing matches. For N reference words, S substitutions, D deletions and I insertions, correct words equal N - S - D. Accuracy is correct divided by N. Word error rate is (S + D + I) / N and can exceed 100%. Seven-day rates use the combined denominators. An unscorable day leaves a gap. A genuine zero score appears as 0%. Transcript agreement says nothing about pronunciation or technical correctness.

The input signature detects changed evidence. SQLite retains reference identifiers and hashes, interval boundaries, decisions, change reasons, counts and correction provenance. It omits raw targets, transcripts, media and résumés. Keep any source records that you need for later review in private storage.

```sh
cd "$HOME/Library/Application Support/Roleplay Desk/Practice/Reports"
sqlite3 -readonly practice.sqlite3 <<'SQL'
SELECT day, session_id, d.active_seconds, d.speaking_seconds
FROM session_days AS d JOIN current_sessions USING (input_id)
ORDER BY day, session_id;
SELECT session_id, question_id, revision_id, scorable, exclusion,
       correct, ref_words, substitutions, deletions, insertions, accuracy, wer
FROM attempts JOIN current_sessions USING (input_id)
ORDER BY attempted_at;
SELECT day, report_revision, input_cutoff, metrics_version, file_ref, generated_at
FROM daily_reports ORDER BY day, report_revision;
SQL
```

## Reproduce the synthetic week from source

```sh
scripts/report-deps.sh
demo="$(mktemp -d)"
python3 tests/practice_week.py | scripts/desk report --directory "$demo" import
scripts/desk report --directory "$demo" daily 2026-12-26 --json
python3 -m unittest discover -s tests -p 'test_practice*.py'
```

The six sessions span seven dates with one empty day. Expect 47 active minutes and 15 of 16 correct reference words on the final day, with one substitution and one insertion. The week has 211 active minutes, 54 of 66 correct words and 13 errors.
