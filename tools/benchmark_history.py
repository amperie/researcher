"""Measure repeated workspace-history reads against disposable fixtures.

Run from the repository root with: python -m tools.benchmark_history
The fixture and all writes stay inside a TemporaryDirectory. No providers,
database connections, or UI actions are used; timings are local observations.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from web import progress


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--files", type=int, default=3000)
    parser.add_argument("--families", type=int, default=500)
    parser.add_argument("--queries", type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.families <= args.files or args.queries < 2:
        parser.error("Require 1 <= families <= files and at least 2 queries")

    with TemporaryDirectory(prefix="history-benchmark-") as location:
        root = Path(location)
        folder = root / "dev/state/example/history"
        folder.mkdir(parents=True)
        for index in range(args.files):
            family = str(index * args.families // args.files)
            (folder / f"{index:010d}.json").write_text(json.dumps({
                "date": f"2026-01-{index % 28 + 1:02d}T00:00:00+00:00",
                "stage": "evaluate",
                "state": {"root_run_family_id": family, "research_direction": f"trial {family}",
                          "trial_context": {"id": family}, "metrics": {"value": index}},
                "writes": ["metrics"],
            }), encoding="utf-8")

        durations = []
        parses = 0
        original = progress.read

        def counted(path):
            nonlocal parses
            parses += 1
            return original(path)

        expected = None
        # Every result must represent the identical, complete fixture.
        with patch.object(progress, "runtime_path", lambda path: Path(path)), patch.object(progress, "read", counted):
            for _ in range(args.queries):
                start = perf_counter()
                families = progress.history(root)
                durations.append((perf_counter() - start) * 1000)
                assert len(families) == args.families
                assert sum(len(items) for items in families.values()) == args.files
                if expected is None:
                    expected = families
                else:
                    assert families == expected
        print(json.dumps(dict(files=args.files, families=args.families, queries=args.queries,
                              parses=parses, median_ms=round(median(durations), 2),
                              cold_ms=round(durations[0], 2),
                              warm_median_ms=round(median(durations[1:]), 2))))


if __name__ == "__main__":
    main()
