"""Point Mac replay checks at the same extracted app without installing it."""

import os
import sys
from pathlib import Path

APP = (
    Path(
        os.environ.get(
            "ROLEPLAY_TEST_RESOURCES",
            Path.home() / "Applications/Roleplay Desk.app/Contents/Resources",
        )
    )
    .expanduser()
    .resolve()
)
if not (APP / "scripts/relay.py").is_file():
    raise SystemExit("Set ROLEPLAY_TEST_RESOURCES to the app's Contents/Resources")
sys.dont_write_bytecode = True
sys.path.insert(0, str(APP))
