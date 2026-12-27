# Changelog

## [1.2.0](https://github.com/newdarwindev/roleplay-desk/releases/tag/v1.2.0) · 27 December 2026

- Open an offline practice library from the idle Desk menu. Rehearse a fictional AI support assistant interview, work through four rounds and eight follow-ups, sketch an answer and compose your own interviews.
- Review suggestions, compare changes and save new revisions. Optional daily reports include manually timed turns, reviewed question decisions and separate rubric ratings. Progress shows seven days of activity and verifies saved PDFs before opening them.
- Watch [three synthetic browser tests](https://newdarwindev.github.io/roleplay-desk/#test-recordings) recorded on the self-hosted Strix runner. GitHub Actions, the release and the guide use the same ZIP. All recordings are silent and use temporary practice data.

## [1.1.5](https://github.com/newdarwindev/roleplay-desk/releases/tag/v1.1.5) · 27 December 2026

- Added opt-in daily practice PDFs, seven-day charts and local SQLite history. Review speaker timing, question decisions and requested changes. Compare retained scripted answers with reviewed targets using word accuracy and word error rate. The new browser timer uses the existing 100 prompts without recording audio.
- The Mac download includes the report command and its PDF libraries. The browser preview and downloaded report use the same reviewed content.
- The Strix controller can request XFCE display and Linux sleep protection for the active session. This is off by default. The health response reports each request separately when enabled. Stopping or expiring a session releases its requests. An unavailable desktop service leaves the session usable.

## [1.1.4](https://github.com/newdarwindev/roleplay-desk/releases/tag/v1.1.4) · 25 December 2026

- The Mac relay holds a temporary power assertion through capture, caption shutdown and video export. It releases the assertion when the relay exits, including after a failed take.
- The two-question mock gives you ten minutes and a separate choice on each turn. Submit checked Python or continue after speaking without submitting the draft. Both paths still require your microphone reply and the matching suggestion.
- Insert the current example with **Control + Option + V**. Word and edit shortcuts work in the focused mock editor without Accessibility permission. The editor accepts complete Python examples with Windows or Mac line endings.
- Strix watches the Desk window for workspace changes. It retries slow placement and waits for a fresh registration on startup, avoiding repeated full desktop scans and restarts.
- The relay retries a temporarily busy recognizer without counting a batch twice. Its local summary records per-channel audio byte counts, peak backlog, retries, unacknowledged bytes and shutdown status. A failed stop or truncated audio input cannot pass verification.
- The practice page explains missing Mac permissions and unavailable captions. It stops the countdown after a connection failure and provides **End early** after a reload.
- Desk reuses the same capture filter for recordings and snapshots, including an exact-window fallback for its floating panel. Stale callbacks cannot finish a later take. Without a safe exclusion, the panel stays off during capture. Check third-party sharing previews separately.

## [1.1.3](https://github.com/newdarwindev/roleplay-desk/releases/tag/v1.1.3) · 25 December 2026

- Both practice modes check for live mic data before the first question. The relay reports the first queued audio frame from each source without logging its contents.
- The short check shows a 20-second countdown and can stop early when it recognizes the line. It waits for the final transcript and export before deciding whether the answer matched. This includes words returned as the stream closed.
- Separate messages explain missing mic data and an unrecognized answer. The [illustrated guide](https://newdarwindev.github.io/roleplay-desk/#short) shows both cases.
- A cancellation, a different recording, missing speech or a broken stream still prevents a pass. Review and delivery verification remain mandatory. Installing this ad hoc build may require approving Mac permissions again.

## [1.1.2](https://github.com/newdarwindev/roleplay-desk/releases/tag/v1.1.2) · 25 December 2026

Incremental maintenance release. [Version 1.1.1 release notes](https://github.com/newdarwindev/roleplay-desk/releases/tag/v1.1.1).

- The private Strix HTTPS stream can negotiate lossless per-batch DEFLATE for framed audio. Earlier clients and servers continue using uncompressed audio. The Mac can queue up to 120 seconds of two-channel audio and send larger batches to catch up. The network indicator shows the waiting audio first as the queue grows. Hover for compression savings, retries and drops. This cannot guarantee zero loss or low latency on a poor network.
- A conservative filter suppresses loud speaker echoes when microphone audio overlaps interviewer playback. Garbled opening words may still be recognized.
- An ad hoc update can cause macOS to ask for microphone, screen, system audio or local network permissions again. Check and grant the required permissions after updating.

## [1.1.1](https://github.com/newdarwindev/roleplay-desk/releases/tag/v1.1.1) · 24 December 2026

Incremental maintenance release.

- **Control + Option + B** opens Safari at the Strix live view, `https://roleplay-desk.local:47652/`. Desk pairs only that view. The limited pairing is separate from the temporary audio and controller key. A direct unpaired visit shows a safe waiting page.
- If the certificate is not trusted, Desk asks the user to choose **Trust Strix for Safari…**. macOS then asks them to authenticate. Desk trusts only the verified current Strix server certificate for `roleplay-desk.local` in their login Keychain. Safari opens after trust succeeds. This adds no system-wide authority and does not bypass certificate checks. The Mac app's bundled certificate trust remains separate.
- Practice interview pages stay on the Mac loopback address for recording start and stop. The translucent overlay remains a private Mac native view. Desk's own capture filtering does not exclude it from every third-party screen-sharing tool.
- Keep conventional technical names intact and spell out abbreviations in spoken answers.

## [1.1.0](https://github.com/newdarwindev/roleplay-desk/releases/tag/v1.1.0) · 24 December 2026

- The two-question mock now asks for a Python compatibility check and a revision that counts missing fields. The same editor retains the first answer. Each step checks the submitted code locally and waits for a spoken reply. Bring a real résumé for the follow-up.
- The Codex prompt, 100 practice answers and demo dialogue now use ordinary sentence case, conventional technical names and expanded abbreviations. Distinct steps and results appear as short bullets.
- View the desk in the Mac browser or a resizable translucent panel. Both render the live transcript, highlighted code, KaTeX and speech cues from bundled assets. Views expire when their take ends.
- Use Control + Option on Mac or Ctrl + Alt on Strix with C to copy and E to run the current example. Mac execution of custom examples requires a local Strix grant for the problem. Only the displayed program can run, in the existing isolated terminal.
- Use N with the same modifiers to step through a copied snippet. M updates selected text to the new version, one change per press. Practice typos are followed by a correction step. Editor content stays local.
- Use Control + Option + B to open the browser and Control + Option + O to toggle the floating window. Desk filters the floating window from its own captures. Third-party display sharing may include it.
- Added checks for live panel delivery, trusted preset execution, stale requests, view expiry, Unicode edits, hotkeys and the new Mac views. [See setup and limitations](https://newdarwindev.github.io/roleplay-desk/#shortcuts).

## [1.0.0](https://github.com/newdarwindev/roleplay-desk/releases/tag/v1.0.0) · 24 December 2026

### First release

- A Mac menu bar recorder captures the primary display, system audio and microphone, then verifies a 1440-pixel-wide, 15 fps MP4.
- The bundled Codex skill runs a single spoken check, two-question résumé practice or a checked interview on the site the user opens. Delivery includes restricted Drive verification and a Slack link readback.
- The short check selects one of 100 spoken AI and ML prompts across evaluation, machine learning, tokenization, parallel computing and system design. All 100 include KaTeX and color-matched speech. Twenty also include runnable Python programs with time and space analysis.
- The private Strix service accepts HTTPS audio with a short-lived per-session key. The client includes public trust material. A login entry opens the display on its own XFCE workspace.
- The maximized borderless desk opens separate xterm.js terminal tabs inside its right pane. Pastel backgrounds pair exact code expressions with formula terms. A Python harness runs final expressions and numerical examples in isolation. Formulas and code appear above the spoken lines. Microphone recognition colors matched words and underlines the next one.
- Related turns share one problem. Reset from the Mac menu, the desk button or Ctrl + Option/Alt + P. The compact header counts connected Mac, Codex and delivery clients.
- The answer fills the available space, follows incoming text and supports syntax highlighting, Copy and isolated terminal execution. Requested screenshots appear in a temporary gallery. CPU, memory, recognition timing, delivery state and answer token estimates stay in the compact header.
- Structured résumé and vacancy metadata, captions and suggested answers are stored as text in a local Strix SQLite history. The history viewer supports read-only replay.

### Compatibility

Apple Silicon and macOS 27 or later. This build uses an ad hoc signature. See [the usage guide](https://newdarwindev.github.io/roleplay-desk/) for setup, permissions and delivery.
