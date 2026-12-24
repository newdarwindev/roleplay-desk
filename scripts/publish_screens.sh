#!/bin/bash
# Publish only known, generated PNGs on a media-only branch.
set -euo pipefail
side="$1"
[[ "$GITHUB_REPOSITORY" == newdarwindev/roleplay-desk && "$GITHUB_REF" == refs/heads/main ]]
case "$side" in
  mac) names=(menu modes permissions browser floating ready question speak saving captured passed mic-missing reply-unmatched longer vacancy resume delivered) ;;
  strix) names=(connected waiting streaming formula reading preview gallery context code terminal shortcuts followup reset encode review drive slack stopped history replay) ;;
  *) exit 2 ;;
esac
repo="$GITHUB_WORKSPACE/build/publisher"
out="$GITHUB_WORKSPACE/build/shots/$side"
cd "$repo"
export GIT_INDEX_FILE="$RUNNER_TEMP/guide-index-$GITHUB_RUN_ID-$side"
if git ls-remote --exit-code --heads origin refs/heads/guide-media >/dev/null ; then
  git fetch --no-tags --depth=1 origin refs/heads/guide-media
  previous=$(git rev-parse FETCH_HEAD)
  git read-tree "$previous"
  set -- -p "$previous"
else
  git read-tree --empty
  set --
fi
for name in "${names[@]}"; do
  file="$out/$name.png"
  python3 - "$file" <<'PY'
import struct,sys
from pathlib import Path
file=Path(sys.argv[1])
assert file.is_file() and not file.is_symlink()
data=file.read_bytes()
assert 1800 < len(data) < 3000000 and data[:8]==b"\x89PNG\r\n\x1a\n"
width,height=struct.unpack(">II",data[16:24])
assert 150<=width<=3200 and 45<=height<=2100, (width,height)
PY
  blob=$(git hash-object -w --stdin <"$file")
  git update-index --add --cacheinfo "100644,$blob,$side/$name.png"
done
stamp=$(printf '%s\n' "$GITHUB_SHA $GITHUB_RUN_ID" | git hash-object -w --stdin)
git update-index --add --cacheinfo "100644,$stamp,$side/revision.txt"
tree=$(git write-tree)
commit=$(git -c user.name='github-actions[bot]' -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
  commit-tree "$tree" "$@" -m "docs: capture $side product states from $GITHUB_SHA")
git push origin "$commit:refs/heads/guide-media"
echo "Published $side examples at $commit"
