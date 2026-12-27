#!/bin/bash
# Build an isolated bundle. Installation and publication are separate operations.
set -euo pipefail
cd "$(dirname "$0")/.."
version=$(cat VERSION)
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
revision=$(git rev-parse HEAD)
test "$(uname -m)" = arm64
if [[ ! -s build/server.pem ]]; then
  echo 'Run scripts/trust.sh with the matching successful Release run first.' >&2
  exit 1
fi
openssl verify -CAfile build/server.pem build/server.pem
openssl x509 -in build/server.pem -noout -checkend 604800
stage=$(mktemp -d build/bundle.XXXXXXXX)
app="$stage/Roleplay Desk.app"
resources="$app/Contents/Resources"
mkdir -p "$app/Contents/MacOS" "$resources/scripts" "$resources/src"
swiftc -O -swift-version 5 -target arm64-apple-macos27.0 src/main.swift src/MacField.swift src/MacCompanion.swift src/CaptureSafety.swift -o "$app/Contents/MacOS/RoleplayDesk"
swift scripts/icon.swift "$stage/RoleplayDesk.iconset"
iconutil -c icns "$stage/RoleplayDesk.iconset" -o "$resources/RoleplayDesk.icns"
cp src/Info.plist "$app/Contents/"
for field in CFBundleVersion CFBundleShortVersionString; do
  plutil -replace "$field" -string "$version" "$app/Contents/Info.plist"
done
plutil -lint "$app/Contents/Info.plist"
cp build/server.pem VERSION "$resources/"
printf '%s\n' "$revision" >"$resources/REVISION"
cp scripts/{desk,client.py,companion.py,browser_link.py,browser_trust.py,exercise.py,compress.py,preflight.py,questions.py,relay.py} "$resources/scripts/"
cp src/practice_library.py src/profile_schema.py src/steps.py src/web_assets.py "$resources/src/"
npm ci --prefix panel --ignore-scripts --no-audit --no-fund
npm run build --prefix panel
/usr/bin/python3 -B scripts/companion.py --pack "$resources/panel"
cp scripts/{practice,practice_form,practice_insights,practice_report,practice_history,practice_metrics,practice_review,practice_pdf,practice_session}.py "$resources/scripts/"
scripts/report-deps.sh "$resources/report-deps"
# Copy only the intended inputs. No untracked files, sessions, caches or local settings.
while IFS= read -r path; do
  case "$path" in
    mock/practice/ai-system-design.json|mock/practice/*.html|mock/practice/*.css|mock/practice/*.js) ;;
    mock/practice/*) echo "Unexpected practice asset" >&2; exit 1 ;;
  esac
  mkdir -p "$resources/$(dirname "$path")"
  cp "$path" "$resources/$path"
done < <(git ls-files -- mock .agents/skills/roleplay-desk)
# Local development can validate skill edits before their commit.
cp .agents/skills/roleplay-desk/references/*.md "$resources/.agents/skills/roleplay-desk/references/"
test -e "$resources/.agents/skills/roleplay-desk/SKILL.md"
test -x "$resources/scripts/desk"
test "$(find "$resources/mock/audio/short" -type f -name '*.mp3'|wc -l|tr -d ' ')" = 100
if grep -q 'PRIVATE KEY' "$resources/server.pem" || find "$resources" \( -name '*.key' -o -name '*.wav' -o -name '*.dat' -o -name '*.sqlite3' \) | grep -q .; then
  echo "Unexpected material in the application" >&2
  exit 1
fi
if [[ -n "${SIGNING_IDENTITY:-}" ]]; then
  codesign --force --options runtime --timestamp --sign "$SIGNING_IDENTITY" "$app"
else
  codesign --force --sign - --identifier dev.newdarwin.RoleplayDesk "$app"
fi
codesign --verify --strict --verbose=2 "$app"
printf '%s\n' "$PWD/$app" > build/current-app
printf '%s\n' "$PWD/$app"
