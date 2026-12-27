# Releasing Roleplay Desk

A deployment updates the private Strix service. A release attaches the matching Mac client to a versioned GitHub tag. Keep the candidate ZIP unchanged through verification and publication.

## 1. Prepare the desktop and Mac

The Strix runner runs under the signed-in XFCE user on a private LAN. Use the trusted main branch only. Keep the workflow triggers restricted to main pushes and maintainer dispatches. Never execute pull request code on the desktop runner.

- Install the Linux distribution packages providing Python with venv, system NumPy, SciPy, pandas and python3-xlib, Python GI bindings for AT-SPI 2 and GTK 3, the AT-SPI bus and ATK bridge, Git, OpenSSL, curl, avahi-utils, iproute2, systemd user services, X11, XFCE with Xfconf, wmctrl, xprop, Chromium, Xvfb, xdotool, D-Bus, xclip, bubblewrap, prlimit, Node and npm, GCC, G++ and SQLite.
- Run `scripts/strix.sh` on that account once to create the speech environment, cache English recognition and verify the reference speech fixture. The optional CUDA setup requires a compatible GPU, matching runtime libraries and a locally cached model. Keep the CPU model for fallback.
- Keep the project runner named `strix-roleplay` with the `self-hosted`, `linux`, `x64` and `strix` labels. Use the existing account. The recording step downloads Playwright's video helper and a hash-pinned Linux x86-64 encoder to the build area. It needs Chromium with H.264 playback and Poppler’s `pdftoppm` to show the exact verified PDF preview. Select **GitHub Actions** as the Pages source and make sure the `github-pages` environment permits deployment from main.
- Use an Apple Silicon Mac with macOS 27 or later, Xcode, GitHub CLI, Node, npm, the system Python 3.9 interpreter, FFmpeg and FFprobe in `/opt/homebrew/bin`. Check the Mac and Strix share the intended private LAN.
- Bump `VERSION`, `src/Info.plist` and `EXPECTED_VERSION` in `tests/released_mac.py`, update the display package and lockfile version, document changes in [CHANGELOG.md](CHANGELOG.md) and prepare `releases/vVERSION.md`. Include signing status, compatibility, instructions and known limitations.

## 2. Verify and deploy

Run these commands from a clean main checkout after pushing the intended release commit.

~~~sh
revision=$(git rev-parse HEAD)
gh run list --workflow strix.yml --commit "$revision"
gh workflow run release.yml --ref main -f revision="$revision"
gh run list --workflow release.yml --commit "$revision"
gh run watch RUN_ID --exit-status
~~~

Confirm both [Strix CI](https://github.com/newdarwindev/roleplay-desk/actions/workflows/strix.yml) and [Release](https://github.com/newdarwindev/roleplay-desk/actions/workflows/release.yml) succeeded at that commit. The release job checks for an idle service, prepares a revision directory, installs the login entry and user units, and switches the desktop to the new revision. It checks speech over HTTPS, then replays all 100 prompts and stops the worker. A failed deployment check restores the previous service when one exists.

The health and browser checks use the IPv4 address advertised by Strix. Brief discovery and connection failures can trigger up to three attempts, or fifteen for startup after a restart. Certificate and HTTP errors fail immediately. A partial response never replaces a verified file.

The controller advertises `roleplay-desk.local:47652`. The service creates its own LAN certificate authority on first use. Its public certificate and fingerprint are the only trust material exported through Actions. Both private keys stay on Strix. Deployments preserve the authority so existing clients keep connecting. The Mac app's bundled trust for its service connection remains separate from Safari trust. If the certificate is not trusted, **Control + Option + B** must ask the user to choose **Trust Strix for Safari…** in Desk. macOS then asks them to authenticate. Desk trusts only the verified current Strix server certificate for `roleplay-desk.local` in their own login Keychain. Safari opens after trust succeeds. Never ask them to trust a system-wide authority or bypass TLS verification. Never print session keys or upload the service data directory.

## 3. Package and test the exact candidate

~~~sh
scripts/release.sh prepare RUN_ID
scripts/release.sh install
~~~

Preparation validates the repository, release job, branch, revision, tests and certificate before compiling. It signs the app, creates a ZIP, checks its SHA-256 and inspects a fresh extraction. The candidate and checksum live under `build/release-COMMIT/`. Installation preserves the previous app under `build/previous.*/`. Quit an idle recorder before replacing it.

Without `SIGNING_IDENTITY` the result is ad hoc signed. Declare that clearly. A Developer ID release requires an appropriate Apple signing identity and notarization before packaging. Do not label a build as notarized based on a local signature check.

An ad hoc update can cause macOS to request the app's microphone, screen, system audio or local network permissions again. After installing an update, check the permissions in Desk and complete any fresh macOS prompts before accepting a recording.

On the test Mac, check permission status from the menu. For an extracted candidate, set the resource directory to that exact copy before running the replays. Leave the variable unset to check an installed app. Run the following with the verified reference WAV available locally.

~~~sh
export ROLEPLAY_TEST_RESOURCES="$app/Contents/Resources"
scripts/desk health
/usr/bin/caffeinate -is /usr/bin/python3 -B tests/load_replay.py --live
/usr/bin/caffeinate -is /usr/bin/python3 -B tests/live_http.py build/reference.wav
/usr/bin/caffeinate -is /usr/bin/python3 -B tests/read_along.py
/usr/bin/caffeinate -is /usr/bin/python3 -B tests/disconnect.py build/reference.wav
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -B tests/mac_relay.py build/reference.wav
/usr/bin/python3 -B tests/latency.py build/reference.wav
~~~

The first four commands exercise the client without launching the recording relay. Their temporary sleep protection keeps a background Mac from exceeding the service's idle limit. The relay itself holds a power assertion until export finishes. Verify that its assertion disappears after it exits.

The load replay compares every frame in four accelerated 15-minute streams, including a simulated 115-second queue and legacy uncompressed transport. The queue simulation does not model an actual 115-second network outage. The optional `--live` step sends a 42-second prerecorded backlog to idle Strix. Require six correctly labelled speech turns, an empty queue and a clean stop. A second replay ends without trailing silence and checks that the final microphone-channel caption arrives with the stop response.

Check the practice features against the same extracted candidate with `ROLEPLAY_TEST_RESOURCES` set as above. Use the Mac system Python 3.9 interpreter with a compatible Playwright package and Chrome. The bundle includes the PDF wheels for that interpreter. The tests run in temporary directories and start no recorder.

~~~sh
for check in report_browser practice_pilot practice_matrix practice_board practice_composer practice_compare practice_progress practice_visible_prompt practice_display; do
  /usr/bin/python3 -B "tests/$check.py" || exit 1
done
~~~

Run `scripts/guide_menu.sh --compile-only` for the synthetic capture policy checks and `python tests/linked_mock.py` for typed answers, spoken replies, interruptions, reloading and cancellation.

For the focused editor check, use a Mac with Google Chrome, Playwright and Accessibility enabled for the test host. Ask the operator to pause typing. Run `python tests/mac_editor.py --foreground`. Its temporary window checks actual input events for the two linked answers, selection inside Unicode text, password and read-only rejection. It closes its own browser and never uses the clipboard. Also verify the app's own Accessibility permission after installation.

For a full export test, fetch the generated guide images and run the Mac check below. It uses fictional screens and two existing prompts in continuous 48 kHz and 44.1 kHz tracks. It verifies the full 15-minute export, the 13,500 decoded video frames and the position of both spoken samples in every minute. The test uses temporary files and never opens a device.

~~~sh
git fetch origin refs/heads/guide-media:refs/remotes/origin/guide-media
/usr/bin/python3 -B tests/export_duration.py
~~~

For a longer transport check, reserve the idle desk and run `/usr/bin/python3 -B tests/endurance.py` on the test Mac. It paces two different prerecorded prompts through the selected relay at 48 kHz and 44.1 kHz for 15 minutes. Verify 30 channel-labelled captions, 15 example submissions, zero dropped frames and a clean worker exit. Use `--minutes 1` for a quick diagnostic. This replay uses temporary state. It never opens the camera, microphone or screen, never submits a delivery and cannot provide a live pass.

For the lossless audio checks, exercise negotiated lossless per-batch DEFLATE between new peers and raw PCM fallback with an older peer. Compare decoded framed audio byte for byte. Exercise a constrained link and confirm catch-up uses larger bounded batches and added queue headroom. These measures do not guarantee delivery or latency on a poor network. Check overlapping microphone and interviewer playback with loud speaker echo and garbled opening words to assess the conservative filter.

With the user's approval, use **Desk → Trust Strix for Safari…** or `scripts/desk trust-browser` in the signed-in Mac session. The prompt is specific to the current HTTPS leaf and hostname. Verify with `/usr/bin/python3 -B scripts/browser_trust.py --check`. A certificate change requires new approval. Check the Safari address after a paired open and verify that an unpaired visitor sees only the waiting screen.

On each release Mac run `/usr/bin/python3 -B tests/released_mac.py --live` against the installed build. Run them sequentially because the service allows one session. It checks the signature, assets, HTTPS version and an idle service. It then submits bundled question 017, verifies the displayed Python sample, requests execution in a Strix terminal, resets the problem and checks that the old request is rejected. This is a transport and control test. It cannot issue a microphone pass.

Test the Safari and translucent Mac views with `uv run --no-project --with playwright python tests/companion_view.py build/view-check "$(cat build/current-app)/Contents/Resources/panel"`. Expect six global shortcuts without Accessibility approval and eight with it. Verify that Control + Option + N and M work locally in the focused mock editor when the two global editing shortcuts are absent. Control + Option + B must open Safari at `https://roleplay-desk.local:47652/` on Strix, pairing only the view Desk opened. The pairing is separate from the temporary audio and controller key. A direct unpaired visit must show only a safe waiting page. If trust is missing, verify that Desk asks the user to choose **Trust Strix for Safari…**, macOS asks them to authenticate, and Safari opens only after Desk trusts the verified current server certificate for `roleplay-desk.local` in the user's login Keychain. Never accept a system-wide authority or bypass. Practice interview pages must remain on the Mac loopback address for recording start and stop. Check text entry in a blank ordinary editor after granting Accessibility. Verify one press, key release, selection replacement and an interrupted edit. Confirm both a Desk snapshot and a recorded frame omit the floating panel. This filtering is private to Desk's Mac native view; other screen-sharing clients choose their own capture filters. Re-check authorization on each updated Mac.

For the practice controller, test denied recording permissions, unavailable captions, a missing mic before playback, a split reply completed at shutdown, an incomplete reply, a cancelled check and replacement by a different take. Verify that the countdown ends on saving, the messages explain each failure, and no failed recording receives a receipt. Inspect the final `relay summary` in the local log for a zero worker exit, zero dropped frames, zero unacknowledged bytes and a null failure. Preserve human verification requirements.

When publishing without replacing a working install, extract the candidate and public ZIP into separate temporary folders. Run `/usr/bin/python3 -B tests/released_mac.py --live --resources "$app/Contents/Resources"` on the extracted app. Use isolated test directories for synthetic relay runs. Leave the installed app, existing receipts and Mac privacy settings untouched. Document which checks used fixtures and which used a person speaking into the installed app. A synthetic check cannot qualify a participant for a real session.

For acceptance of an installed build, complete one live short website check with the participant's permission. When testing the public download, perform this step after installing that verified download. Review the picture, both voices and the answer on Strix. Check the restricted Drive checksum and Slack link readback. Verify the confirmed receipt and that the recognizer stopped. The actual résumé and site are required only for the corresponding guided modes. Never start a real interview as a deployment test.

## 4. Publish and check the download

Review the tracked tree, Git history, release files, recordings and workflow logs for private material before public distribution. Preparation downloads the successful Strix run's original test ZIP. It checks the runner, commit, workflow, attempt, exact file list and SHA-256 digests. Open each clip and confirm that it shows only synthetic browser content. The publish command attaches both tested ZIPs and their checksums to the release, publishes it and dispatches the Pages workflow on main. Keep the tag immutable.

~~~sh
scripts/release.sh publish
version=$(cat VERSION)
mkdir -p build/download
gh release download "v$version" --dir build/download
(cd build/download && shasum -a 256 -c SHA256SUMS test-recordings.zip.sha256)
~~~

Check the public release links, verify the downloaded app on another compatible Mac and confirm the Strix connection. Update the README and the guide under `docs/`, including changes, links and compatibility. Verify the public site from the second Mac.

### Check the illustrated guide

[Strix CI](https://github.com/newdarwindev/roleplay-desk/actions/workflows/strix.yml) runs the suite on the self-hosted runner, then records the daily PDF flow, two-question mock and offline library. Playwright captures only fresh browser contexts. Raw WebM files stay in temporary storage. The runner checks each silent H.264 MP4, JPEG poster and the guide's playback before uploading `test-recordings-COMMIT-ATTEMPT` for 90 days. The job summary links the artifact. Do not upload the workspace, session directories, logs or source recordings.

The [Publish guide workflow](https://github.com/newdarwindev/roleplay-desk/actions/workflows/pages.yml) verifies that the tagged release, current main and Strix artifact agree, then stages the four static guide files, approved media, manifest and original ZIP. Publishing runs separately from the tests. A failed check leaves the last successful site in place. To retry publication of the same release during artifact retention, dispatch it with the original successful **Strix CI** run ID.

~~~sh
gh workflow run pages.yml --ref main -f run_id="$(cat "build/release-$(git rev-parse HEAD)/ci-run")"
gh run list --workflow pages.yml --commit "$(git rev-parse HEAD)"
~~~

The [Guide screenshots workflow](https://github.com/newdarwindev/roleplay-desk/actions/workflows/guide.yml) runs on trusted main changes to the UI, fixtures and guide. Strix renders the workspace in an isolated virtual display. A disposable hosted Mac builds the AppKit menu and floating panel fixtures and runs the two practice pages. If the hosted pool is unavailable, dispatch the workflow on main and select the alternate architecture. The Mac job also exercises the packaged browser control path and captures a WebKit snapshot of the floating panel with fictional data. The recorder release always targets Apple Silicon.

Verify both `revision.txt` files on the [guide-media branch](https://github.com/newdarwindev/roleplay-desk/tree/guide-media) match the screenshot run and commit. That branch contains only generated PNGs and their revision stamps. Never substitute images from the personal desktop. Once Pages and both capture jobs succeed, run `python tests/guide_site.py --live --playback` with Playwright and Chromium or Google Chrome installed. This checks the 37 unique screenshots, mobile layout, internal links, keyboard navigation, manifest, posters and playback of all three MP4s.

## Recovery

Stop a failed take before deploying. Preserve its original recording until delivery has been verified. To undo an application change, restore the saved app from the local backup while the recorder is closed. For a service regression, revert the code on main and dispatch a new deployment at the reverted revision. Keep the local history database and the authority intact. If the authority must change, prepare and distribute a matching new client. Do not move a public release tag.
