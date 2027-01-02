"""Pytest fixtures for the AutoCAD Master v4.1 regression suite.

Run from the repository root:
    python -B -m pytest -p no:cacheprovider tests -q
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


def run_python_script(script_name: str, *args: object, cwd: Path | None = None, timeout: int = 300):
    """Run a scripts/*.py as a subprocess with -B and parse JSON stdout when possible."""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    cmd = [sys.executable, "-B", str(SCRIPTS_DIR / script_name), *[str(a) for a in args]]
    proc = subprocess.run(
        cmd,
        cwd=str(cwd or REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    data = None
    if proc.stdout.strip():
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            data = None
    return proc, data


@pytest.fixture
def py_script():
    return run_python_script
