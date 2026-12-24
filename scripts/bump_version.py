#!/usr/bin/env python3
"""Set the version in every file that carries it. Add the entry in CHANGELOG.md by hand.

Usage: python3 scripts/bump_version.py 0.9.0
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    if len(sys.argv) != 2 or not re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?", sys.argv[1]):
        sys.exit(__doc__)
    version = sys.argv[1]
    (ROOT / "VERSION").write_text(version + "\n", encoding="utf-8")

    for folder in ("desktop", "mobile"):
        for name in ("package.json", "package-lock.json"):
            path = ROOT / folder / name
            data = json.loads(path.read_text(encoding="utf-8"))
            data["version"] = version
            if name == "package-lock.json":
                data["packages"][""]["version"] = version
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # The new cache name makes browsers drop the files of the old version.
    worker = ROOT / "frontend" / "sw.js"
    text, count = re.subn(r'"panelcraft-ai-v[^"]+"', f'"panelcraft-ai-v{version}"', worker.read_text(encoding="utf-8"))
    if count != 1:
        sys.exit("The cache name in frontend/sw.js was not found.")
    worker.write_text(text, encoding="utf-8")

    print(f"Version {version} is set. Next: add it to CHANGELOG.md, commit, then tag v{version}.")


if __name__ == "__main__":
    main()
