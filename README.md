<p align="center">
  <img src="https://newdarwindev.github.io/roleplay-desk/icon.png" width="84" alt="">
</p>

<h1 align="center">Roleplay Desk</h1>
<p align="center"><strong>Record from the Mac menu bar. Follow live answers on Mac and Strix.</strong></p>

<p align="center">
  <a href="https://github.com/newdarwindev/roleplay-desk/releases/tag/v1.2.0"><img alt="Release 1.2.0" src="https://img.shields.io/badge/1.2.0-Apple%20Silicon-163847?style=flat-square"></a>
  <a href="https://github.com/newdarwindev/roleplay-desk/actions/workflows/strix.yml"><img alt="Strix CI" src="https://github.com/newdarwindev/roleplay-desk/actions/workflows/strix.yml/badge.svg"></a>
  <a href="https://github.com/newdarwindev/roleplay-desk/actions/workflows/release.yml"><img alt="Release deployment" src="https://github.com/newdarwindev/roleplay-desk/actions/workflows/release.yml/badge.svg"></a>
</p>

<p align="center"><a href="https://github.com/newdarwindev/roleplay-desk/releases/download/v1.2.0/Roleplay-Desk-1.2.0-macos-arm64.zip"><strong>Download for Mac ↓</strong></a> · <a href="https://newdarwindev.github.io/roleplay-desk/"><strong>Illustrated guide</strong></a> · <a href="https://newdarwindev.github.io/roleplay-desk/#test-recordings">Watch the tests</a> · <a href="https://github.com/newdarwindev/roleplay-desk/releases/latest">Release notes</a> · <a href="CHANGELOG.md">Changelog</a></p>

## Practice system design offline

Choose **Desk → Open practice library** while the recorder is idle. The library opens in your browser on this Mac. It works without a microphone, a résumé or a connection to Strix.

1. Start **AI System Design: Mock** to design a support assistant that cites the right manual, handles uncertain requests and stays within a budget. There are four rounds and eight follow-ups. Choose **Candidate rehearsal** to see outlines and answers or **Interviewer** to answer first.
2. Pick 30, 45 or 60 minutes. Sketch on the whiteboard, confirm a visible question or open a separate answer window. **Suggest a change** keeps feedback in your local review queue. **Create interview** lets you write and reorder your own rounds.
3. For a report, enable **Review for a daily PDF** before starting. Time the speakers manually, review the decisions and save. **Progress** shows the last seven days and lets you open earlier PDF revisions. Free-form answers use a rubric. Only retained scripted answers with a verified transcript and reference contribute to word accuracy and WER.

The catalog lives in `~/Library/Application Support/Roleplay Desk/Practice/scenarios.sqlite3`. Opening it creates no report. Your original 100 technical prompts and recording workflow are unchanged. From a checkout, run `scripts/report-deps.sh` once and then `scripts/desk practice --open`.

### Watch the tests

[Play three silent recordings in the guide](https://newdarwindev.github.io/roleplay-desk/#test-recordings) or [download the full ZIP](https://github.com/newdarwindev/roleplay-desk/releases/download/v1.2.0/test-recordings.zip) and its [SHA-256](https://github.com/newdarwindev/roleplay-desk/releases/download/v1.2.0/test-recordings.zip.sha256). The self-hosted Strix runner records browser tests with fictional sessions. The ZIP contains MP4s, JPEG posters and a manifest linking the tests to their Actions run and commit. The [publication procedure](RELEASING.md#check-the-illustrated-guide) verifies the same archive for GitHub Pages and the release.

## Daily practice reports

The Mac app includes a timer for 100 technical prompts and a local PDF exporter. To start a session from the installed app, run this command in Terminal.

```sh
"$HOME/Applications/Roleplay Desk.app/Contents/Resources/scripts/desk" report session --open
```

From a source checkout, install the PDF libraries once before opening a session.

```sh
scripts/report-deps.sh
scripts/desk report session --open
```

Choose a prompt, time each speaker and mark any requested change. At the end, review your intervals, keep or discard each question and optionally supply verified transcripts for retained scripts. Save to compare the day with yesterday and the past week. The PDF shows elapsed, active and speaking time, question decisions, word accuracy and word error rate (WER). The timer uses no microphone or network service.

The local history and PDFs live in `~/Library/Application Support/Roleplay Desk/Practice/Reports/`. The [review and export guide](.agents/skills/roleplay-desk/references/reports.md) also covers completed short or two-question practice takes, corrections, SQLite queries and a synthetic seven-day demo. Existing recordings, delivery receipts and interview passes are unchanged.

## Version 1.2.0

**27 December 2026** · Offline AI system design, practice progress and recorded browser tests · [Deployment checks](https://github.com/newdarwindev/roleplay-desk/actions/workflows/release.yml) · [Source at v1.2.0](https://github.com/newdarwindev/roleplay-desk/tree/v1.2.0) · [Checksum](https://github.com/newdarwindev/roleplay-desk/releases/download/v1.2.0/SHA256SUMS)

**Strix display during a session** · The controller can ask XFCE to keep the display awake and Linux to prevent idle sleep during a session. The feature is off by default. To opt in, set `ROLEPLAY_DESK_KEEP_AWAKE=1` for the controller service and restart it while idle. If the service lacks a desktop name, set `ROLEPLAY_DESK_AWAKE_DESKTOP=XFCE` only after confirming the signed-in desktop is XFCE. Check both `session_awake.system` and `session_awake.display` in the health response during a session. A partial result means only one request succeeded. Ending the session releases the requests. Remove the opt-in and restart while idle to turn it off. Confirm visibility and manual locking in person before relying on this feature.

**Two-question practice** · You can answer aloud on either turn without submitting code. Use **Insert example** or **⌃ ⌥ V** to bring the current Python example into the editor. The mock supports word and edit shortcuts without Accessibility permission. [See the exercise →](https://newdarwindev.github.io/roleplay-desk/#practice)

**A steadier Strix display** · Desk tracks its own window to avoid restarts on busy desktops. It retries slow display startup and temporary speech queue delays. A local summary in each take’s `relay.log` records audio byte counts, retries, peak backlog and shutdown status without including speech or credentials.

**Long recordings** · Desk temporarily prevents idle sleep during capture and export. Your display and lock settings stay unchanged. Keep the Mac open and connected to the LAN throughout the take.

**Short mic check** · Wait for **SPEAK NOW** and read the line once. The countdown allows up to 20 seconds. Desk checks the complete transcript after the audio stream closes.

| What the page says | What to do |
|---|---|
| **Recording permission needed** | Choose **Check permissions**, enable the microphone and screen recording with system audio in macOS, then reopen the idle app. |
| **Strix captions unavailable** | Wait for saving to finish, choose **Check Strix** and check the Strix desktop before starting a new take. |
| **No live microphone signal** | Check the Mac’s input and microphone permission. Once Desk is idle, reopen it and start a new check. |
| **Couldn’t confirm the spoken line** | Check the input level and read the full line once on a fresh check. |
| **Saving → Pending** | Keep the page open. Desk checks the video and the operator verifies delivery. |
| **Passed** | The recording and requested delivery have been verified. |

[See the mic check in pictures →](https://newdarwindev.github.io/roleplay-desk/#short) · [Previous release](https://github.com/newdarwindev/roleplay-desk/releases/tag/v1.1.5)

The Mac and Strix retain the lossless audio compression, two-minute buffer and playback echo filtering from 1.1.2. A prolonged network interruption can still disrupt captions.

**⌃ ⌥ B** opens Safari at `https://roleplay-desk.local:47652/`. Desk pairs only that view. The separate local practice page controls recording on the Mac. [See the controls and limits →](https://newdarwindev.github.io/roleplay-desk/#shortcuts)

If the certificate is not trusted, Desk asks you to choose **Trust Strix for Safari…**. macOS then asks you to authenticate. Desk trusts only the verified current Strix server certificate for `roleplay-desk.local` in your login Keychain. Safari opens after trust succeeds. This adds no system-wide authority and does not bypass a certificate warning. The Mac app's bundled certificate trust works separately.

[![The desk pairs highlighted Python and cost formulas with a spoken explanation and an isolated terminal](https://raw.githubusercontent.com/newdarwindev/roleplay-desk/guide-media/strix/terminal.png)](https://newdarwindev.github.io/roleplay-desk/#workspace)

**The words to say are at the bottom.** The answer integrates the question’s subject and assumptions directly into a short spoken explanation. Short bullets separate steps. The spoken text spells out abbreviations and keeps names such as NumPy and PyTorch intact. The microphone drives a word-by-word reading cue. Highlighted code and typeset math sit above the answer. Color connects each expression to the matching cost or variable. Execute opens an isolated terminal tab inside the desk.

## First run

1. On an Apple Silicon Mac running macOS 27 or later, [download the ZIP](https://github.com/newdarwindev/roleplay-desk/releases/download/v1.2.0/Roleplay-Desk-1.2.0-macos-arm64.zip), verify its [SHA-256](https://github.com/newdarwindev/roleplay-desk/releases/download/v1.2.0/SHA256SUMS), unzip and move **Roleplay Desk** to Applications. This build is ad hoc signed and has no Apple notarization. macOS may ask you to grant the app's permissions again after an update. See [Apple's first-open guidance](https://support.apple.com/en-us/102445).
2. Open the app. Choose **Desk → Check permissions**, allow microphone and screen/system audio recording, then choose **Check Strix**. The Mac and the configured Strix host must share the private network.
3. Choose **Copy Codex request → 1 Short mock + upload**. Paste it into a persistent Codex session on this Mac. Confirm the restricted Drive folder and Slack destination. Keep unrelated content off the main display.
4. On the Mac loopback practice site, press **Start mic check**. Read the line once when **SPEAK NOW** appears. Wait for **PASSED**. A pending result still needs review and delivery verification.

| Mode | Required context | Outcome |
|---|---|---|
| [01 · Short check](https://newdarwindev.github.io/roleplay-desk/#short) | Fictional résumé and vacancy | One of 100 prerecorded artificial intelligence and machine learning questions, one live mic reply and a verified upload |
| [02 · Two-question practice](https://newdarwindev.github.io/roleplay-desk/#practice) | Your real résumé and a fictional vacancy | Explain a Python check and a real work example, with optional code on each turn, then verify delivery |
| [03 · User-opened interview](https://newdarwindev.github.io/roleplay-desk/#interview) | Your real résumé, actual job description, consent and an unused short pass | The user opens the site and authorizes the take. The interview gets its own recording and verified upload |

### Try the two-question exercise

Provide a real résumé privately to Codex and approve one shareable excerpt. The fictional vacancy asks you to check whether a database change preserves every old field. Enter `result = old_fields <= new_fields` and explain how to test it. The interviewer then asks for a count. Revise the same line to `result = len(old_fields - new_fields)` and explain what you owned and measured in the selected work example.

The website checks the Python structure locally without executing your submission. You have ten minutes for both spoken replies. You can choose **Next question without code** or **Finish without code** after speaking. These buttons leave any draft out of the submission. The recording includes the editor and the approved excerpt. [See both steps →](https://newdarwindev.github.io/roleplay-desk/#practice)

### Controls

| Action | Mac | Strix |
|---|---|---|
| Copy selected snippet | **⌃ ⌥ C** | **Ctrl Alt C** |
| Paste from the clipboard | **⌘ V** | Use your editor’s paste shortcut |
| Insert the current example in the mock | **⌃ ⌥ V** or **Insert example** | Mac only |
| Execute in a new Strix terminal | **⌃ ⌥ E** | **Ctrl Alt E** |
| Type next word or symbol | **⌃ ⌥ N** | **Ctrl Alt N** |
| Apply next edit | **⌃ ⌥ M** | **Ctrl Alt M** |
| Open the Strix browser view | **⌃ ⌥ B** | Mac only |
| Toggle the floating view | **⌃ ⌥ O** | — |
| Reset the current problem | **⌃ ⌥ P** or menu | **Ctrl Alt P** or **Reset problem** |
| Start or stop manual recording | **⌃ ⌥ R** or menu | Mac only |
| Close completed terminal | — | **Return** in a focused tab or **×** |
| Open instructions | **Desk → Open usage guide** | [Guide](https://newdarwindev.github.io/roleplay-desk/) |

**Choose the example.** The first complete block is selected by default. Click another block to change the target. Copy uses the clipboard of the computer where the shortcut was pressed. Execute runs the reviewed example on Strix. The 20 bundled Python examples are preapproved. For custom code, select **Allow Mac** on the Strix desk to enable Mac execution until reset or stop.

**In the mock editor**, press **⌃ ⌥ C** to copy an example and **⌘ V** to paste it. You can also click **Insert example** or press **⌃ ⌥ V** when the example is ready. The mock supports word and edit shortcuts without macOS Accessibility permission.

**For other Mac editors**, choose **Desk → Set up text editing…** to grant Accessibility. Copy with Desk, place the caret in a supported editable field and tap **N** with the modifiers above. To revise an example, copy the replacement with Desk, select the old snippet and tap **M**. Each press changes one word, operator or range. A practice typo takes one more press to correct. Editor text stays on its computer. A reset or stop clears the Mac’s last Desk copy if nothing has replaced it. Some editors lack the required accessibility controls. Secure fields and terminals are excluded.

**Check sharing before presenting.** Desk excludes its own application or the exact floating window from recordings and snapshots. If it cannot establish either exclusion, the panel stays off for that take. Browser tabs and other apps' display shares may show Desk. [Apple describes the old window sharing flag as obsolete](https://developer.apple.com/documentation/appkit/nswindow/sharingtype-swift.enum). Close the panel or share a specific window and check the preview.

Follow-ups retain the problem and previous answer. Reset clears the working problem and terminals. It preserves the ongoing recording, résumé, vacancy and interview history. Use the guided workflow for checked interviews.

## Local checks

Run `python3 -m unittest discover -s tests -p 'test_practice*.py'` after installing the PDF dependencies for that interpreter. Test the private session page with `python3 tests/report_browser.py` using Playwright and Chrome or Chromium. Both checks use temporary storage and synthetic sessions.

The system audio track carries the interviewer and the microphone carries your reply. For solo roleplay, begin a turn with “Interviewer” or “Candidate” to switch the microphone label. Use headphones if the room produces echo.

The bundled [offline demo](mock/index.html) can play both voices for a sound check. A guided mic check always requires your own spoken reply on the one-question page. The [operator instructions](.agents/skills/roleplay-desk/references/mic-check.md) cover check receipts, retries and delivery.

## Deployment and privacy

The release client includes the public trust certificate for the configured LAN service. A short-lived key is issued for each recording over HTTPS. The Strix browser view has a limited pairing for the single view Desk opened, separate from the audio and controller key. A direct unpaired visit receives only a safe waiting page. No client SSH login or model API key is used. If the certificate is not trusted, Desk asks the user to choose **Trust Strix for Safari…**. macOS asks them to authenticate. Desk trusts only the verified current Strix server certificate for `roleplay-desk.local` in their login Keychain, then opens Safari. This does not add a system-wide authority or replace the app's separate bundled trust. Never bypass certificate verification. The practice pages remain on the Mac loopback address.

- **Mac** uses system Python and Homebrew FFmpeg/FFprobe. The default export is a readable 1440-pixel-wide, 15 fps MP4. Full video stays on the Mac through review.
- **Strix** receives separate microphone and system audio streams, structured context and operator-requested previews. Its local SQLite history stores interview text and résumé metadata. The temporary screenshot gallery clears at stop.
- **Delivery** uses the operator's authorized connectors. The operator checks the Drive checksum and access, posts the agreed link and reads it back in Slack. Obtain permission to record, assist and share before starting.

[Operator skill](.agents/skills/roleplay-desk/SKILL.md) · [Release procedure](RELEASING.md) · [Public changes](CHANGELOG.md) · [Release archive](https://github.com/newdarwindev/roleplay-desk/releases)

[Guide screenshots](https://github.com/newdarwindev/roleplay-desk/actions/workflows/guide.yml) are generated from fictional sessions on disposable macOS and virtual XFCE displays.

## On-device microphone captions

On an Apple Silicon Mac running macOS 27 or later, build the standalone local
caption panel with `scripts/build-local.sh`. Open the resulting app with
`open "$(cat build/current-local-app)"`. Choose English or Russian, then select
**Start microphone captions** and allow microphone and speech recognition access.
Enable Dictation in System Settings → Keyboard if macOS reports that Dictation
is disabled.

The panel requires Apple's on-device recognizer for the selected language.
It displays partial and completed microphone captions with an input level meter.
Closing the panel stops microphone capture. Transcripts stay in the app's memory.
This local app captions microphone input only and does not provide the recording,
system-audio, operator-answer or delivery workflow of the full Desk app.
