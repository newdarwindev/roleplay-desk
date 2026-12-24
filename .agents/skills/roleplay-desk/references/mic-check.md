# One-question microphone and delivery check

## Run the mock website

1. Read both fictional fields in [the mock profile](../../../../mock/profile.json). Confirm the requested delivery scope and exact destinations. Use the same Mac, mic, browser, Strix display and output path as the upcoming session. Close or hide unrelated screen content.
2. Keep `scripts/desk preflight drive slack` running in a command session for Drive and a Slack link. Use `drive` alone for Drive-only delivery or `local` only for explicitly local sessions. Never downgrade scope to get a pass. Open the printed loopback URL in the foreground browser. Opening the page does not record. The random selection comes from 100 recorded prompts. For an explicitly selected topic or reproducible diagnostic, append `--question 017` or any three-digit ID from 001 to 100. The local page expires after ten minutes without a phase change. Only explicit diagnostic requests may use a reduced delivery scope.
3. Tell the participant to read the line aloud once when **YOUR TURN · SPEAK NOW** appears. Click **Start mic check** once when ready. The website waits for REC, Strix Listening and live microphone data for this take before playing the question. If there is no signal, wait for Desk to be idle, check the Mac input and permissions, reopen the app and use a new check. The controller sends the fictional answer to the Roleplay Desk workspace for this check only and waits for the spoken line on the mic channel. The countdown allows up to 20 seconds. Recording stops early when the line is recognized. During **Saving**, let Desk finish reading the live transcript through the final session event. A segment may arrive as the audio stream closes. Do not prompt the participant to repeat the line during saving or review.
4. Watch for CAPTURED with the session ID, MP4 and checksum. Check the Mac is Ready, the relay log lists `transport https` and `endpoint exit 0`, and `scripts/desk health` reports the controller idle. Never accept an earlier transport's pass. If interrupted, verify whether that same take is still recording and stop it if needed. Missing speech, a scripted response, a relay interruption or failed export requires a new check. A missing signal and a final transcript that could not confirm the line have separate hints. Follow the matching hint. Never send a failed take.

## Review, deliver and confirm

Open `~/Movies/Roleplay Desk/CHECK_ID/`. Review readable frames and listen for each question and the participant's reply in the export. The longer mock requires two of each. Use the same review and upload steps for a real recording, with no mock confirmation for the real recording itself. Verify the corresponding transcript, Strix response and shutdown. Check for unrelated screen content. Do not approve missing or substituted speech.

Update the [activity indicators](profile.md) while reviewing and delivering each take. Use the authorized connectors. For Drive upload the reviewed MP4 to the agreed restricted folder, read back its parent, access, URL and SHA-256, and compare to the local file. For Slack post the verified Drive link in the agreed channel or thread and read back that exact message and link. Preserve existing access. If interrupted, look up the matching upload or post and resume verification. Never invent a receipt.

Run `scripts/desk confirm CHECK_ID` with one JSON object on stdin. Supply the actual check ID and set `reviewed` to true only after review. For Drive include `drive_url` and `sha256` from remote metadata. For Slack also include `slack_url` from the actual post and `slack_readback` set to true after readback. Omit fields for unrequested destinations. The command validates the operator's evidence locally. It does not access the connectors itself.

```json
{"session":"<check ID>","reviewed":true,"drive_url":"<verified file URL>","sha256":"<remote SHA-256>","slack_url":"<message permalink>","slack_readback":true}
```

Require PASSED and check `check.json`. If the page was closed or missed the update, run `scripts/desk result CHECK_ID` and open its URL to display the verified result without recording or reposting. Apply the user's retention instructions to this original only after verification. Keep the verified export for the single-use check. Report the result and stop here for a standalone test.

## Start the authorized real session

Wait for the user to open the real website and identify the job description on the visible page. Recheck actual job description and résumé context. Repeat the website check if the mic, browser audio, display, delivery destination or setup changed, or another take intervened. Never reuse an older check. Only on a request to start, pass a JSON object to `scripts/desk real CHECK_ID` through stdin with the [structured candidate and vacancy](profile.md) and `user_opened` true, `site` set to the visible HTTPS origin without query parameters or access tokens, `fictional` false, `job_description` and `resume` containing the relevant actual context, and `targets` matching the verified scope, for example `["drive","slack"]`. Keep private material out of command arguments, shell history and logs. Do not pass the mock profile.

The command claims the check once. Verify the new REC ID matches the check's `used` file and wait for matching Strix Listening. If a start fails, inspect state before retrying. A claimed check cannot be reused. A later handoff resumes this same session only.
