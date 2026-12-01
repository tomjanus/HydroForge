---
name: ci-gate-local
description: Checks that all CI/CD quality gates pass locally before pushing to GitHub, preventing remote CI failures and the need for small fix commits.
---
# CI Gate Local Check

## Overview

Run the CI/CD quality gate pipeline locally before every push to GitHub. This skill ensures that all linting, type checking, testing, and building steps pass on your machine before you push, preventing the frustration of remote CI failures and the need to commit small fixes one after another.

**Core principle**: "Test locally, push once." If a gate fails locally, fix it before committing. If it passes locally, it should pass on remote (assuming identical environment).

## When to Use

- **Before every push** to any branch, especially before pushing to `main`
- **After making changes** to verify they don't break existing quality gates
- **When debugging CI failures** — reproduce the failure locally first
- **Before creating a pull request** — ensure the PR will start with all checks green
- **When switching branches** — re-verify the gate for the new codebase state

## The Local CI Gate Pipeline

Every change should pass these gates locally before pushing:

```
Local CI Gate
    │
    ▼
┌─────────────────────┐
│  FORMATTING CHECK     │  black --check .
│   ↓ pass              │
│  LINT CHECK          │  flake8 .
│   ↓ pass              │
│  TYPE CHECK          │  mypy .
│   ↓ pass              │
│  UNIT TESTS          │  pytest -v --cov=hydroforge --cov-report=term-missing
│   ↓ pass              │
│  BUILD               │  python -m build (or python -m build --sdist --wheel)
│   ↓ pass              │
│  INSTALL CHECK       │  pip install --no-deps dist/hydroforge-*.whl
└─────────────────────┘
    │
    ▼
  Ready to push
```

**No gate can be skipped.** If lint fails, fix lint — don't disable the rule. If a test fails, fix the code — don't skip the test.

## How to Run the Local Gate

### Prerequisites

Ensure you have the development dependencies installed:

```bash
pip install -e ".[dev]"
# or install individual tools:
pip install black flake8 mypy pytest pytest-cov build twine
```

### Run the Full Gate

```bash
# Formatting check
black --check .

# Linting
flake8 .

# Type checking
mypy .

# Run tests with coverage
pytest -v --cov=hydroforge --cov-report=term-missing

# Build the package
python -m build

# Verify installation
pip install --no-deps dist/hydroforge-*.whl
```

### Quick Check (Lint + Test Only)

If you're in a hurry, at minimum run:

```bash
flake8 .
pytest -v --cov=hydroforge --cov-report=term-missing
```

## Common Issues and Fixes

| Failure Type | Local Fix | CI Equivalent |
|---|---|---|
| `black --check` fails | `black .` to auto-format | Same check runs in CI |
| `flake8` failures | Fix style issues or run `flake8 --select=E,F,W` to see only errors | Same lint runs in CI |
| `mypy` errors | Fix type annotations | Same type check runs in CI |
| `pytest` failures | Fix the failing test(s) | Same test suite runs in CI |
| Build failures | Fix build configuration | Same build step runs in CI |

## Feedback Loop

When the local gate fails:

1. **Read the error output carefully** — it's the same output you'd see on remote CI
2. **Fix the issue in the code** — make the minimal change needed
3. **Re-run the gate** — verify the fix passes
4. **Commit the fix** — one focused commit per issue
5. **Push** — remote CI should now pass on the first run

**Anti-pattern**: Don't disable CI checks to make the pipeline pass. If a check is genuinely unnecessary for your change, consider whether the CI pipeline should be configured with path filters to skip unrelated gates (see CI Optimization guidelines).

## Integration with the ci-cd-and-automation Skill

This skill complements the existing `ci-cd-and-automation` skill:

- **ci-cd-and-automation** defines the CI pipeline configuration (`.github/workflows/ci.yml`)
- **ci-gate-local** teaches you how to run those same checks locally

Use them together: the automation skill sets up the remote pipeline; the local gate check skill ensures you can verify it passes before pushing.

## Verification

After setting up local CI gate checking:

- [ ] All quality gates run successfully locally (`black`, `flake8`, `mypy`, `pytest`, `build`)
- [ ] You can identify and fix failures before pushing
- [ ] Your git history doesn't contain "small fix" commits from remote CI failures
- [ ] Branch protection can merge PRs immediately after push (all checks already green)

## Red Flags

- Running `black --check` or `flake8` for the first time after weeks of development
- Skipping the local gate because "it's just a small change"
- Not running tests locally before pushing
- Fixing CI failures by disabling checks rather than fixing the underlying code
- Committing multiple small fixes in one push that could have been caught locally