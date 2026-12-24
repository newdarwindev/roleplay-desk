#!/bin/bash
# The controller raises the Strix display at the beginning of each take.
set -eu
exec "$(dirname "$0")/desk" health
