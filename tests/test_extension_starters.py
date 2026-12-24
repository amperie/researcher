"""Run the documented independent provider starters in disposable storage."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "extensions"


def command(*args, env=None, input=None):
    return subprocess.run([sys.executable, *map(str, args)], cwd=ROOT,
                          env=env, input=input, text=True, capture_output=True, timeout=90)


@pytest.mark.parametrize("starter", ["mixed", "stage", "domain", "batch"])
def test_independent_starter(starter):
    if starter == "mixed" and not shutil.which("node"):
        pytest.skip("Node is required for the independent mixed-runtime starter")
    result = command(EXAMPLES / starter / "check.py")
    assert result.returncode == 0, result.stderr + result.stdout
    assert "passed" in result.stdout


def test_static_profile_preflight_and_negative(tmp_path):
    result = command("tools/check_profile.py", EXAMPLES / "stage/stage_fixture.yaml")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["steps"] == ["domain_measure", "domain_report"]
    bad = tmp_path / "bad.yaml"
    # Refer to the real manifest but request an undeclared capability.
    profile = (EXAMPLES / "stage/stage_fixture.yaml").read_text()
    profile = profile.replace("provider.json", str(EXAMPLES / "stage/provider.json"))
    bad.write_text(profile.replace("method: report", "method: absent"))
    result = command("tools/check_profile.py", bad)
    assert result.returncode == 2
    assert "missing required methods" in result.stderr

    result = command("tools/check_profile.py", EXAMPLES / "domain/domain_fixture.yaml",
                     "--require-method", "build_memory_records")
    assert result.returncode == 0, result.stderr
    assert "build_memory_records" in json.loads(result.stdout)["adapter_methods"]


def test_documented_stage_cli_run_and_scoped_resume(tmp_path):
    env = {**os.environ, "DEV_ROOT": str(tmp_path / "dev"),
           "RESEARCHER_PROFILES": str(EXAMPLES / "stage")}
    base = ["main.py", "--profile", "stage_fixture", "--local-results-dir", tmp_path / "results"]
    result = command(*base, "--direction", "Deterministic fixture", env=env, input="1\n")
    assert result.returncode == 0, result.stderr + result.stdout
    folder = tmp_path / "dev/state/stage_fixture/runs"
    snapshot, = folder.glob("*/after_domain_measure.json")
    before = snapshot.read_bytes()
    result = command(*base, "--start-node", "domain_report", "--resume-snapshot", snapshot,
                     env=env, input="1\n")
    assert result.returncode == 0, result.stderr + result.stdout
    assert snapshot.read_bytes() == before
    rows = [json.loads(p.read_text()) for p in folder.glob("*/after_domain_report.json")]
    assert len(rows) == 2 and rows[0]["extensions"] == rows[1]["extensions"]
