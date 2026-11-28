"""Local demo: `make demo FILE=...`. Runs `te transcribe` with every output format and chapters.

The result goes to the same folder layout as the CLI, out/<clip>--<job>/, with a manifest that
holds checksums (see docs/DECISIONS.md, D-095). It needs the API running (`make dev`) and
TE_API_KEY in the environment (the key from `make seed`). Use `te transcribe` directly for other
formats or options.
"""

import sys

from transcribe_engine.cli.main import main

DEMO_FLAGS = ["--formats", "json,txt,srt,vtt", "--chapters", "--out", "out"]


def demo(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write("usage: python scripts/demo.py <audio file>\n")
        return 1
    return main(["transcribe", argv[1], *DEMO_FLAGS])


if __name__ == "__main__":
    raise SystemExit(demo(sys.argv))
