#!/bin/bash
# Build the standalone on-device microphone caption app.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build
stage=$(mktemp -d build/local.XXXXXXXX)
app="$stage/Roleplay Desk Local.app"
mkdir -p "$app/Contents/MacOS"
cp src/Info.plist "$app/Contents/Info.plist"
/usr/libexec/PlistBuddy \
  -c 'Set :CFBundleIdentifier dev.newdarwin.RoleplayDeskLocal' \
  -c 'Set :CFBundleName Roleplay Desk Local' \
  -c 'Set :NSMicrophoneUsageDescription Caption your microphone on this Mac.' \
  -c 'Add :NSSpeechRecognitionUsageDescription string Transcribe speech using the on-device recognizer.' \
  -c 'Delete :NSLocalNetworkUsageDescription' \
  -c 'Delete :NSAudioCaptureUsageDescription' \
  -c 'Delete :CFBundleIconFile' "$app/Contents/Info.plist"
swiftc -O -swift-version 5 -target arm64-apple-macos27.0 \
  src/LocalMain.swift src/LocalCaptions.swift \
  -o "$app/Contents/MacOS/RoleplayDesk"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
plutil -lint "$app/Contents/Info.plist"
printf '%s\n' "$PWD/$app" > build/current-local-app
printf '%s\n' "$PWD/$app"
