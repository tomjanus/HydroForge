"""Tests for the Stage 4 sampling examples."""

import subprocess
import sys
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _run(script: str) -> subprocess.CompletedProcess:
    root = _repo_root()
    return subprocess.run(
        [sys.executable, str(root / "examples" / "sampling" / script)],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
    )


def test_independent_example_runs():
    result = _run("ex2_independent_sampling.py")
    assert result.returncode == 0, result.stderr
    assert "Generated 8 scenarios" in result.stdout


def test_gaussian_copula_example_runs():
    result = _run("ex3_gaussian_copula.py")
    assert result.returncode == 0, result.stderr
    assert "Generated 128 scenarios" in result.stdout
    assert "Weight sum: 1.000000" in result.stdout
    assert "Observed sample correlation" in result.stdout


def test_conditional_scenarios_example_runs():
    result = _run("ex4_conditional_scenarios.py")
    assert result.returncode == 0, result.stderr
    assert "backend mapper" in result.stdout
    assert "weighted mean failure_state" in result.stdout


def test_static_custom_sampler_example_runs():
    result = _run("ex5_static_custom_sampler.py")
    assert result.returncode == 0, result.stderr
    assert "Generated 4 scenarios" in result.stdout
