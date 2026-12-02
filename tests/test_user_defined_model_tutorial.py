"""Tests for the simulator-independent user-defined model tutorial."""

import builtins
import re
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

_SCENARIO_LINE = re.compile(
    r"^(?P<id>scenario-[0-9a-f]+): gain=(?P<gain>-?\d+\.\d+), "
    r"output=(?P<output>-?\d+\.\d+)$"
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _run_tutorial() -> subprocess.CompletedProcess:
    root = _repo_root()
    return subprocess.run(
        [
            sys.executable,
            str(root / "examples" / "tutorials" / "user_defined_model.py"),
        ],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
    )


def test_tutorial_runs_without_optional_solver_imports(monkeypatch, capsys):
    original_import = builtins.__import__
    optional_backends = {"ptsnet", "tsnet", "tsnetplus"}
    attempted_optional_imports = []

    def guarded_import(name, *args, **kwargs):
        if name.split(".", maxsplit=1)[0] in optional_backends:
            attempted_optional_imports.append(name)
            raise ImportError(f"optional backend import blocked in test: {name}")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    script = _repo_root() / "examples" / "tutorials" / "user_defined_model.py"
    runpy.run_path(str(script), run_name="__main__")

    assert attempted_optional_imports == []
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert len(lines) == 4


def test_tutorial_runs_generic_model_mapper_workflow():
    result = _run_tutorial()
    assert result.returncode == 0, result.stderr

    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert len(lines) == 4, result.stdout

    scenario_ids = set()
    for line in lines:
        match = _SCENARIO_LINE.match(line)
        assert match is not None, line
        scenario_ids.add(match.group("id"))
        gain = float(match.group("gain"))
        output = float(match.group("output"))
        # The toy model computes output = gain * input with input fixed at 2.0.
        assert output == pytest.approx(2.0 * gain, abs=1e-5)

    assert len(scenario_ids) == 4
