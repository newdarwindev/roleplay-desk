# Roleplay Desk

![Strix CI](https://github.com/newdarwindev/roleplay-desk/actions/workflows/strix.yml/badge.svg)

The Mac records the main display, system sound and default microphone. A temporary
English speech recognizer on Strix receives two audio channels over HTTPS. The Term
workspace shows the transcript and a manually supplied answer. No model API key
or inbound network access is required. The one-question check serves its page
only on the Mac's loopback interface.

## Installation

On the Mac use macOS 27 or later, Xcode with Swift and Python 3.9, Homebrew
FFmpeg at `/opt/homebrew/bin`, and the public certificate from the Strix release job.
Strix needs Python 3.14 with venv, tmux, kitty, wmctrl, an X11 session on :0,
and the Term desktop at index zero.

```sh
scripts/build.sh
scripts/display.sh
open "$HOME/Applications/Roleplay Desk.app"
```

Grant the app Microphone and Screen & System Audio Recording access in
Privacy & Security. Quit and reopen if requested. The local build is ad hoc
signed, so rebuilding may require a new grant. Quit Desk before rebuilding.

Run `scripts/strix.sh` once on the Strix desktop account. Deploy the controller using the Release workflow. It advertises `roleplay-desk.local` on the private network. The Mac requests a new worker without a login, keeps a temporary session key, and sends audio in ordered HTTPS requests. The release client includes the public TLS certificate.

The default recognizer is faster-whisper base.en in CPU int8 mode.
For the tested NVIDIA setup install nvidia-cublas-cu12==12.4.5.8 and
nvidia-cudnn-cu12==9.1.0.70 in ~/.roleplay-venv on Strix, then create
~/roleplay-desk/gpu. A file named cpu-only in the same directory forces CPU.
Only enable GPU after a successful replay.

## Required one-question check

The [Codex skill](.agents/skills/roleplay-desk/SKILL.md) requires a job description
and résumé. Practice and the mic check use the [fictional pair](mock/profile.json).
For a real interview supply both actual documents separately. Keep them private.

1. The operator checks the Mac grants and Strix Term display, then runs
   `scripts/desk preflight drive slack` and opens its temporary URL in Chrome.
   Use the destination scope authorized for the upcoming session.
2. Click **Start mic check** on the mock website. Wait for **YOUR TURN** and
   read the single line aloud. The Mac stops automatically. The browser never
   plays a candidate answer in this mode.
3. The operator reviews the clip, verifies the restricted Drive upload and
   reads back the Slack link before confirming the check. **Pending** means
   recording stopped and review or delivery is outstanding.
4. A **Passed** check allows one matching real start through `scripts/desk real`
   once the user asks to start and supplies both real documents. A different
   setup, a later recording or a failed test requires another check.

Follow [the operator procedure](.agents/skills/roleplay-desk/references/mic-check.md)
for inputs, delivery evidence, retries and handoff. The skill and the real-start
command enforce this sequence. The raw recorder controls below remain available
for practice and diagnostics.

## Run a practice session

1. Open the browser and check that unrelated notifications are hidden.
2. Use **Control + Option + R** or **◉ Desk → Start / Stop**. Wait for
   **REC** on the Mac and **Listening** on Strix. The shortcut toggles recording.
3. System audio is labeled INTERVIEWER. The microphone starts as YOU.
   For one-person roleplay say “Interviewer” or “Candidate” at the beginning
   of a turn, with a short pause before changing roles. These are channel and
   spoken labels. They cannot identify people from voice alone. Speaker sound
   can also appear in the mic transcript. The operator should ignore duplicates.
4. The operator reads `scripts/desk listen` and pipes a short first-person
   response to `scripts/desk answer SESSION_ID`. The ID is the timestamp
   directory in the listener's first line. The answer replaces the previous
   one. Use `scripts/desk snapshot` for a single local latest.png during
   recording if a coding exercise needs visual context. The relay sends no video.
5. Stop recording. The Mac finalizes original.mp4, stops the HTTPS session,
   mixes audio, scales to 1440 pixels wide at 15 fps, and checks the entire MP4.
   Look in `~/Movies/Roleplay Desk/SESSION_ID/` for Roleplay-SESSION_ID.mp4,
   captions.jsonl and relay.log. Use `scripts/desk status` to diagnose grants.
   If encoding fails, retry with `python3 scripts/compress.py "SESSION_DIR"`.
6. The operator uploads the verified MP4 via Google Drive, confirms the
   remote file and access, sends its link to the agreed Slack destination
   and verifies the message. Only then remove that session's original.mp4.
   The app does not hold cloud credentials, upload on its own or delete originals.

The operator must remain active to answer. The terminal retains its last answer.
Transcripts and that answer remain in ~/roleplay-desk/sessions on Strix.
The temporary recognizer exits on stop or idle timeout. During interruptions the Mac queues up to 6000 audio
packets and retries. Some captions can be lost. Recording remains local.

## Verification

```sh
python3 -m unittest discover -s tests -p test_relay.py
python3 -m unittest discover -s tests -p test_preflight.py
python3 tests/mac_relay.py build/reference.wav
python3 tests/latency.py build/reference.wav
python3 tests/disconnect.py build/reference.wav
```

The replay uses the existing [Whisper speech sample](https://github.com/ggml-org/whisper.cpp/tree/master/samples)
downloaded by scripts/strix.sh. It exercises both channel formats and replaces the
active display. Run only outside a session. Main-branch CI uses the repository's
self-hosted Strix runner and its prepared venv. It tests framing, resampling,
speaker labels, terminal output and recognition on CPU. The Mac still needs a
live display and mic check with audible playback. Verify input levels on both
tracks, a readable screenshot, a manual answer on Term, the compressed file,
endpoint shutdown and private delivery before a user trial.

## Offline browser mock

Open [mock/index.html](mock/index.html) directly from a local checkout. The page
plays six bundled MP3 clips with two synthetic voices made using OpenAI Sound.
It has no live AI, microphone access, external imports or uploads.

- **Start practice** asks three engineering questions. Answer on the Mac mic.
  Select **Next question** at your own pace. **Replay** repeats the current clip.
- **Play both roles** runs the scripted exchange for a hands-free sound check.
  The recognizer marks recognizable sample replies as SAMPLE based on their words.
  Both voices come from system sound. This mode cannot verify real speaker identity.
- **Show transcript** reveals the current script. **End** stops playback and resets.
  Recording in the menu-bar app is independent. Stop that separately.

The recognizer filters similar mic transcripts close to system speech to reduce
speaker echo. The original video retains both tracks. Real simultaneous speech
or an immediate spoken repetition can still lead to imperfect labels.

Run tests/browser.py with Playwright 1.66.1 and /usr/bin/chromium on Strix.
It plays all six files, tests manual and automatic turns, exercises replay and
reset, checks a narrow viewport, and simulates a missing clip. It also checks
the mic page with the actual question audio and simulated controller states.
Only a live check can verify the hardware and delivery.

The speaker filter attenuates quiet mic input for captions while the computer is
playing audio and for 250 ms afterwards. Speak after the prompt for best results.
Run `python tests/mock_speech.py` in the Strix venv for the six-clip voice check
with simulated speaker leakage. Run `python3 tests/replay_capture.py PATH` on
the Mac with the two-track original of a hands-free demo to check real leakage
through the temporary recognizer. This sends both audio tracks to Strix.

## Codex operator

Open Codex in this repository and invoke [`$roleplay-desk`](.agents/skills/roleplay-desk/SKILL.md)
with the practice context or a handoff. For example, “Use $roleplay-desk to resume
the active practice session. Use the background above and wait for the next
interviewer question.” Start a new Codex session if the skill list predates
the checkout.

`scripts/desk context` reports the selected Strix session, question timestamp,
recent turns, audio activity and response phase. Check the Mac recording state
with `scripts/desk status` too. The last Strix session can be stopped.

For live output run `scripts/desk stream SESSION QUESTION_AT` interactively.
Send each bullet on its own line, then a lone period to finish. A new
interviewer segment hides the previous answer and rejects stale streams.
Closing input early shows an interruption. A single complete response can
still be piped to `scripts/desk answer SESSION QUESTION_AT`. This is a manual
line stream. The app does not access the model's private generation state.

The display uses Kitty's OSC 66 protocol to render SAY THIS and the answer
at twice the transcript size. It shows speech activity, connection loss,
waiting time, line arrival and completion. A stale audio heartbeat warns of
a lost relay. The Strix GPU can use the larger English model by caching
`small.en` with faster-whisper in the same venv, then creating
`~/roleplay-desk/small-en`. Removing this marker restores base.en.
