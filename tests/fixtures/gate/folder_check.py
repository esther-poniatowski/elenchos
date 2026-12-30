"""Fake check writing several logs into the folder given as first argument, one per later
argument `<name>:<mode>`, then exiting 1.

- `valid`: a log of tool `linker` holding one error at `path:<name>/a.md`;
- `garbage`: a log that is not JSON;
- `none`: no file, so that a folder argument alone writes no log.
"""

import json
import sys
from pathlib import Path

from sarif_writer import result

folder = Path(sys.argv[1])
folder.mkdir(parents=True, exist_ok=True)
for spec in sys.argv[2:]:
    name, mode = spec.split(":")
    target = folder / f"{name}.sarif"
    if mode == "garbage":
        target.write_text("not a SARIF log", encoding="utf-8")
    elif mode == "valid":
        run = {
            "tool": {"driver": {"name": "linker", "version": "1.0.0"}},
            "columnKind": "unicodeCodePoints",
            "results": [result("links/broken", "error", f"path:{name}/a.md")],
        }
        target.write_text(json.dumps({"version": "2.1.0", "runs": [run]}), encoding="utf-8")
sys.exit(1)
