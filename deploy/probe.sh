#!/bin/bash
# Avahi publishes an IPv4 address. It can briefly disappear on a service restart.
set -euo pipefail
umask 077
authority=${1:?Public CA required}
resource=${2:?Endpoint path required}
output=${3:?Output file required}
attempts=3
if [[ ${4:-} == --startup ]]; then attempts=15; fi
part=$(mktemp "$output.partial.XXXXXXXX")
trap 'rm -f "$part"' EXIT
for ((attempt=1; attempt<=attempts; attempt++)); do
  if curl --ipv4 --fail --silent --show-error --max-time 5 --cacert "$authority" \
    "https://roleplay-desk.local:47652$resource" >"$part"; then
    mv "$part" "$output"
    exit 0
  else
    result=$?
  fi
  # Retry discovery, connection, timeout and interrupted reads only.
  # A certificate rejection or HTTP failure must abort deployment immediately.
  case "$result" in
    6|7|28|52|56) ;;
    *) exit "$result" ;;
  esac
  if (( attempt == attempts )); then exit "$result"; fi
  echo "Retrying Desk GET $resource after curl status $result ($attempt/$attempts)" >&2
  sleep 1
done
