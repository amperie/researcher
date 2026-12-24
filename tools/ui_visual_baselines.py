"""Materialize tracked, text-encoded visual baselines without committing binaries.

Only --capture explicitly replaces the reviewed baselines. Normal test runs
restore the checked-in PNG bytes and never accept new screenshots as truth.
"""
from __future__ import annotations

import argparse
import base64
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "ui" / "tests"
BASELINES = ROOT / "visual-baselines"
SNAPSHOTS = ROOT / ".visual-snapshots"
NAMES = tuple(f"outcome-{width}.png" for width in (1440, 1024, 768, 390, 320)) + (
    "gallery-desktop.png", "archive-ask-mobile.png", "system-storage.png",
)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true", help="Explicitly encode reviewed generated snapshots")
    args = parser.parse_args()
    SNAPSHOTS.mkdir(exist_ok=True)
    BASELINES.mkdir(exist_ok=True)
    for name in NAMES:
        encoded = BASELINES / (name + ".b64")
        snapshot = SNAPSHOTS / name
        data = snapshot.read_bytes() if args.capture else base64.b64decode(encoded.read_bytes(), validate=False)
        if not data.startswith(PNG_SIGNATURE):
            raise ValueError(f"Invalid PNG baseline: {name}")
        if args.capture:
            encoded.write_bytes(base64.encodebytes(data))
        else:
            snapshot.write_bytes(data)
    print(f"{'Captured' if args.capture else 'Restored'} {len(NAMES)} reviewed UI baselines")


if __name__ == "__main__":
    main()
