"""Sandbox entrypoint for predicted-predictions-week-01.

Runs offline in the make.fun grading sandbox (env_secrets: false, no
network). Its only job is to copy the committed PREDICTED.json bind
receipt from the repository root (/bot/PREDICTED.json) to
/output/PREDICTED.json, byte for byte, so two runs produce identical
output. The live trading bot is bot.py, which runs on the entrant's own
machine against https://api.predicted.gg.
"""

import os
import shutil
import sys


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        "/bot/PREDICTED.json",
        os.path.join(here, "PREDICTED.json"),
        os.path.join(os.getcwd(), "PREDICTED.json"),
    ]
    source = next((p for p in candidates if os.path.isfile(p)), None)
    if source is None:
        print("PREDICTED.json not found", file=sys.stderr)
        return 1
    out_dir = "/output" if os.path.isdir("/output") else os.path.join(here, "output")
    os.makedirs(out_dir, exist_ok=True)
    dest = os.path.join(out_dir, "PREDICTED.json")
    if os.path.abspath(source) != os.path.abspath(dest):
        shutil.copyfile(source, dest)
    print(f"copied {source} -> {dest} ({os.path.getsize(dest)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
