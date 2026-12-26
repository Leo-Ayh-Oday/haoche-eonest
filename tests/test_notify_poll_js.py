"""Run the Node-based notification poll regression test via pytest."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_notify_poll_js():
    script = ROOT / "tests" / "js" / "test_notify_poll.mjs"
    r = subprocess.run(["node", str(script)], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stdout + "\n" + r.stderr
    assert "notify poll tests: OK" in r.stdout
