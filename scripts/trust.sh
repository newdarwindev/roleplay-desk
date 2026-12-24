#!/bin/bash
# Retrieve public CA material from a successful trusted release run.
set -euo pipefail
cd "$(dirname "$0")/.."
id="${1:?Specify a successful Release run ID}"
[[ $id =~ ^[0-9]+$ ]] || exit 2
mkdir -p build
sha=$(git rev-parse HEAD)
repo=newdarwindev/roleplay-desk
gh api "repos/$repo/actions/runs/$id" --jq '[.conclusion,.head_sha,.path,.head_branch,.event]|join(" ")' |
  grep -Fx "success $sha .github/workflows/release.yml main workflow_dispatch" >/dev/null
tmp=$(mktemp -d build/.trust.XXXXXXXX)
gh run view --repo "$repo" "$id" --log > "$tmp/log"
sed -nE 's/^.*Z ROLEPLAY_CERT=([A-Za-z0-9+\/=]+)$/\1/p' "$tmp/log" | openssl base64 -d -A > "$tmp/ca.der"
fingerprint=$(sed -nE 's/^.*Z ROLEPLAY_SHA256=([0-9a-f]{64})$/\1/p' "$tmp/log")
[[ $fingerprint =~ ^[a-f0-9]{64}$ ]]
printf '%s  %s\n' "$fingerprint" "$tmp/ca.der" | shasum -a 256 -c -
openssl x509 -inform der -in "$tmp/ca.der" -out "$tmp/server.pem"
openssl x509 -in "$tmp/server.pem" -checkend 604800 -noout
openssl verify -CAfile "$tmp/server.pem" "$tmp/server.pem"
mv "$tmp/server.pem" build/server.pem
printf '%s\n' "$sha" > build/trusted-revision
unlink "$tmp/log"
unlink "$tmp/ca.der"
rmdir "$tmp"
scripts/desk health
