import json
import os
import subprocess
import sys
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def test_example_script_and_notebook_have_matching_code():
    root = _repo_root()
    script = (root / "examples" / "wntr_extended_uncertainty.py").read_text(
        encoding="utf-8"
    )
    notebook = json.loads(
        (root / "examples" / "wntr_extended_uncertainty.ipynb").read_text(
            encoding="utf-8"
        )
    )
    code_cells = [
        "".join(cell.get("source", []))
        for cell in notebook["cells"]
        if cell.get("cell_type") == "code"
    ]

    assert code_cells[0] == script
    assert len(code_cells) == 2
    assert "EXAMPLE_RESULTS" in code_cells[1]


def test_example_script_runs_bounded_synthetic_scenarios():
    root = _repo_root()
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(root / "src")
    command = [
        sys.executable,
        str(root / "examples" / "wntr_extended_uncertainty.py"),
    ]
    runtime_files_before = {path.name for path in root.glob("temp.*")}

    result = subprocess.run(
        command,
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    repeat = subprocess.run(
        command,
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert repeat.returncode == 0, repeat.stderr
    assert result.stdout == repeat.stdout
    assert {path.name for path in root.glob("temp.*")} == runtime_files_before
    assert "Completed 4 bounded synthetic WNTR scenarios" in result.stdout
    assert "weekday_profile" in result.stdout
    assert "weekend_profile" in result.stdout
    assert "valve=ACTIVE" in result.stdout
    assert "valve=CLOSED" in result.stdout
    assert "pump curve head multiplier=" in result.stdout
    assert "junction factors=" in result.stdout
