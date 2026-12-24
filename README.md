<p align="center">
  <img src="https://newdarwindev.github.io/roleplay-desk/icon.png" width="84" alt="">
</p>

<h1 align="center">Roleplay Desk</h1>
<p align="center"><strong>Record on a Mac. Read live captions and worked examples on Strix.</strong></p>

<p align="center">
  <a href="https://github.com/newdarwindev/roleplay-desk/releases/tag/v1.0.0"><img alt="Release 1.0.0" src="https://img.shields.io/badge/1.0.0-Apple%20Silicon-163847?style=flat-square"></a>
  <a href="https://github.com/newdarwindev/roleplay-desk/actions/workflows/strix.yml"><img alt="Strix CI" src="https://github.com/newdarwindev/roleplay-desk/actions/workflows/strix.yml/badge.svg"></a>
  <a href="https://github.com/newdarwindev/roleplay-desk/actions/workflows/release.yml"><img alt="Release deployment" src="https://github.com/newdarwindev/roleplay-desk/actions/workflows/release.yml/badge.svg"></a>
</p>

<p align="center"><a href="https://github.com/newdarwindev/roleplay-desk/releases/download/v1.0.0/Roleplay-Desk-1.0.0-macos-arm64.zip"><strong>Download for Mac ↓</strong></a> · <a href="https://newdarwindev.github.io/roleplay-desk/"><strong>Illustrated guide</strong></a> · <a href="https://github.com/newdarwindev/roleplay-desk/releases/latest">Release notes</a> · <a href="CHANGELOG.md">Changelog</a></p>

## Version 1.0.0

**24 December 2026** · [Verified build](https://github.com/newdarwindev/roleplay-desk/actions/runs/51613920742) · [Source at v1.0.0](https://github.com/newdarwindev/roleplay-desk/tree/v1.0.0) · [Checksum](https://github.com/newdarwindev/roleplay-desk/releases/download/v1.0.0/SHA256SUMS)

The first release brings the menu bar recorder, Codex operator skill, practice website and private Strix caption service together. Speech recognition runs on demand. A persistent Codex session reads the interview, writes the responses and verifies delivery.

[![The desk pairs highlighted Python and cost formulas with a spoken explanation and an isolated terminal](https://raw.githubusercontent.com/newdarwindev/roleplay-desk/guide-media/strix/terminal.png)](https://newdarwindev.github.io/roleplay-desk/#workspace)

**The words to say are at the bottom.** The answer integrates the question’s subject and assumptions directly into a short spoken explanation. The microphone drives a word-by-word reading cue. Highlighted code and typeset math sit above the answer. Color connects each expression to the matching cost or variable. Execute opens an isolated terminal tab inside the desk.

## First run

1. On an Apple Silicon Mac running macOS 27 or later, [download the ZIP](https://github.com/newdarwindev/roleplay-desk/releases/download/v1.0.0/Roleplay-Desk-1.0.0-macos-arm64.zip), verify its [SHA-256](https://github.com/newdarwindev/roleplay-desk/releases/download/v1.0.0/SHA256SUMS), unzip and move **Roleplay Desk** to Applications. This build is ad hoc signed and has no Apple notarization. See [Apple's first-open guidance](https://support.apple.com/en-us/102445).
2. Open the app. Choose **Desk → Check permissions**, allow microphone and screen/system audio recording, then choose **Check Strix**. The Mac and the configured Strix host must share the private network.
3. Choose **Copy Codex request → 1 Short mock + upload**. Paste it into a persistent Codex session on this Mac. Confirm the restricted Drive folder and Slack destination. Keep unrelated content off the main display.
4. On the local practice site, press **Start mic check**. Read the line once when **SPEAK NOW** appears. Wait for **PASSED**. A pending result still needs review and delivery verification.

| Mode | Required context | Outcome |
|---|---|---|
| [01 · Short check](https://newdarwindev.github.io/roleplay-desk/#short) | Fictional résumé and vacancy | One of 100 prerecorded AI/ML questions, one live mic reply and a verified upload |
| [02 · Two-question practice](https://newdarwindev.github.io/roleplay-desk/#practice) | Your real résumé and a fictional vacancy | A job scenario and a question grounded in your experience, then delivery |
| [03 · User-opened interview](https://newdarwindev.github.io/roleplay-desk/#interview) | Your real résumé, actual job description, consent and an unused short pass | The user opens the site and authorizes the take. The interview gets its own recording and verified upload |

### Controls

| Action | Mac | Strix |
|---|---|---|
| Reset the current problem | **⌃ ⌥ P** or menu | **Ctrl Alt P** or **Reset problem** |
| Start or stop manual recording | **⌃ ⌥ R** or menu | Mac only |
| Close completed terminal | — | **Return** in a focused tab or **×** |
| Open instructions | **Desk → Open usage guide** | [Guide](https://newdarwindev.github.io/roleplay-desk/) |

Follow-ups retain the problem and previous answer. Reset clears the working problem and terminals. It preserves the ongoing recording, résumé, vacancy and interview history. Use the guided workflow for checked interviews.

## Local checks

The system audio track carries the interviewer and the microphone carries your reply. For solo roleplay, begin a turn with “Interviewer” or “Candidate” to switch the microphone label. Use headphones if the room produces echo.

The bundled [offline demo](mock/index.html) can play both voices for a sound check. A guided mic check always requires your own spoken reply on the one-question page. The [operator instructions](.agents/skills/roleplay-desk/references/mic-check.md) cover check receipts, retries and delivery.

## Deployment and privacy

The release client includes the public trust certificate for the configured LAN service. A short-lived key is issued for each recording over HTTPS. No client SSH login, model API key or system certificate import is required. An independent installation needs its own service and a matching client build.

- **Mac** uses system Python and Homebrew FFmpeg/FFprobe. The default export is a readable 1440-pixel-wide, 15 fps MP4. Full video stays on the Mac through review.
- **Strix** receives separate microphone and system audio streams, structured context and operator-requested previews. Its local SQLite history stores interview text and résumé metadata. The temporary screenshot gallery clears at stop.
- **Delivery** uses the operator's authorized connectors. The operator checks the Drive checksum and access, posts the agreed link and reads it back in Slack. Obtain permission to record, assist and share before starting.

[Operator skill](.agents/skills/roleplay-desk/SKILL.md) · [Release procedure](RELEASING.md) · [Public changes](CHANGELOG.md) · [Release archive](https://github.com/newdarwindev/roleplay-desk/releases)

[Guide screenshots](https://github.com/newdarwindev/roleplay-desk/actions/workflows/guide.yml) are generated from fictional sessions on disposable macOS and virtual XFCE displays.
