#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
app="$HOME/Applications/Roleplay Desk.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" build
swiftc -swift-version 5 src/main.swift -o build/RoleplayDesk
cp src/Info.plist "$app/Contents/"
cp build/RoleplayDesk "$app/Contents/MacOS/"
cp scripts/relay.py scripts/compress.py "$app/Contents/Resources/"
codesign --force -s - --identifier dev.newdarwin.RoleplayDesk "$app"
