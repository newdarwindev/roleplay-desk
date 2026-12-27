#!/bin/bash
# Prepare, locally test and explicitly publish the same immutable Apple Silicon ZIP.
set -euo pipefail
cd "$(dirname "$0")/.."
repo=newdarwindev/roleplay-desk
action="${1:?prepare RUN_ID | install | publish}"
version=$(cat VERSION)
tag="v$version"
asset="Roleplay-Desk-$version-macos-arm64.zip"
sha=$(git rev-parse HEAD)
out="build/release-$sha"
[[ $(git branch --show-current) = main ]]
[[ $(gh repo view --json nameWithOwner -q .nameWithOwner) = "$repo" ]]
[[ $(gh api "repos/$repo/commits/main" --jq .sha) = "$sha" ]]
[[ -z $(git status --porcelain) ]] || { echo "Commit or set aside outstanding changes first." >&2; exit 1; }
verify() {
  [[ $(cat "$out/revision") = "$sha" ]]
  (cd "$out" && shasum -a 256 -c SHA256SUMS test-recordings.zip.sha256)
  local work
  work=$(mktemp -d "build/extract.XXXXXXXX")
  ditto -x -k "$out/$asset" "$work"
  verified_app="$PWD/$work/Roleplay Desk.app"
  /usr/bin/python3 -B tests/bundle.py "$verified_app"
}
case "$action" in
prepare)
  id="${2:?Pass the successful Release job ID}"
  ci=$(gh run list --repo "$repo" --workflow strix.yml --branch main --commit "$sha" \
    --limit 1 --json databaseId,conclusion -q '.[0] | select(.conclusion == "success") | .databaseId')
  [[ "$ci" =~ ^[0-9]+$ ]] || { echo "Strix CI has not passed for this commit." >&2; exit 1; }
  scripts/trust.sh "$id"
  [[ $(cat build/trusted-revision) = "$sha" ]]
  /usr/bin/python3 -B scripts/replay_assets.py release "$out" "$ci"
  printf '%s\n' "$ci" > "$out/ci-run"
  scripts/build.sh
  app=$(cat build/current-app)
  /usr/bin/python3 -B tests/bundle.py "$app"
  ditto -c -k --keepParent --norsrc --noextattr "$app" "$out/$asset"
  printf '%s\n' "$sha" > "$out/revision"
  printf '%s\n' "$id" > "$out/deployment"
  (cd "$out" && shasum -a 256 "$asset" > SHA256SUMS)
  verify
  echo "Candidate ready in $out"
  ;;
install)
  verify
  if pgrep -x RoleplayDesk >/dev/null; then
    echo "Quit the idle recorder before installing." >&2; exit 1
  fi
  dest="$HOME/Applications/Roleplay Desk.app"
  mkdir -p "$HOME/Applications"
  if [[ -d "$dest" ]]; then
    prior=$(mktemp -d "build/previous.XXXXXXXX")
    mv "$dest" "$prior/Roleplay Desk.app"
  fi
  ditto "$verified_app" "$dest"
  codesign --verify --strict "$dest"
  open "$dest"
  ;;
publish)
  verify
  [[ $(gh repo view "$repo" --json visibility -q .visibility) = PUBLIC ]]
  [[ $(gh api "repos/$repo/actions/runs/$(cat "$out/deployment")" --jq '[.conclusion,.head_sha]|join(" ")') = "success $sha" ]]
  [[ -f "releases/$tag.md" ]]
  gh release create "$tag" --repo "$repo" --target "$sha" --title "Roleplay Desk $version" \
    --draft --notes-file "releases/$tag.md" "$out/$asset" "$out/SHA256SUMS" \
    "$out/test-recordings.zip" "$out/test-recordings.zip.sha256"
  gh release edit "$tag" --repo "$repo" --draft=false --latest
  gh release view "$tag" --repo "$repo" --json url,isDraft,assets -q '{url, isDraft, assets: [.assets[].name]}'
  gh workflow run pages.yml --repo "$repo" --ref main -f "run_id=$(cat "$out/ci-run")"
  ;;
*) echo 'Use prepare RUN_ID, install or publish.' >&2; exit 2 ;;
esac
