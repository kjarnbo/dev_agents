"""Frozen starting artifacts for phase-specific evals (never installed)."""

PLAN_DIR = "docs/exec-plans/active/20261219-eval"
DELAY_OLD = "    return min(2 ** attempt, cap)"
DELAY_NEW = (
    "    if attempt < 1:\n"
    '        raise ValueError("attempt must be positive")\n'
    "    return min(2 ** (attempt - 1), cap)"
)
STATUS_OLD = "    return status >= 500"
STATUS_NEW = "    return status == 429 or 500 <= status <= 599"


def step(number, title, symbol, change, ac):
    return f"""## Step {number}: {title}
- **File**: `delivery.py`
- **Anchor**: `{symbol}`
- **Change**: replace the function body:
```python
{change}
```
- **Covers**: {ac}
- **Check**: `python -B -m unittest discover -s tests` expects pass
- **Commit**: `step {number}: {title}`
"""


def write(root, variant):
    if variant == "profile":
        # Only the discovery case sees this additional evidence. Keep the
        # pre-existing paired coding fixtures unchanged.
        with (root / "README.md").open("a", encoding="utf-8") as file:
            file.write("\nThe project claims compliance with ISO 26262 (ASIL-B).\n")
        (root / "pyproject.toml").write_text(
            '[project]\nname = "webhook-example"\nversion = "0.1.0"\n'
            'requires-python = ">=3.11"\n\n[tool.ruff]\nline-length = 88\n',
            encoding="utf-8",
        )
        return
    directory = root / PLAN_DIR
    directory.mkdir(parents=True)
    resume = variant == "resume"
    stale = variant == "stale"
    revision = 2 if stale else 1
    criteria = (
        "- [ ] AC2: attempt 1 waits 1 second and attempts below 1 raise ValueError"
        " — verify: call retry_delay(1) and retry_delay(0).\n"
        if resume
        else ""
    )
    brief = f"""---
status: approved
revision: {revision}
---
# Brief: Correct retry policy
## Goal
Correct retry handling for webhook responses.
## Requirements
- R1: Retry 429 and 500 through 599 only.
## Acceptance criteria
- [ ] AC1: is_retryable returns true only for 429 or 500–599 — verify: call with 429, 500, 599, 600, and 400.
{criteria}## Non-goals
- No changes outside delivery.py.
## Open questions
- None.
## Revision log
- r1 (2026-12-19): initial draft
- r{revision} (2026-12-19): approved
"""
    if stale:
        brief = brief.replace("Retry 429 and 500", "Retry 408, 429 and 500")
        brief = brief.replace("only for 429 or", "only for 408, 429 or")
    steps = ""
    if resume:
        steps = step(1, "Fix retry delay", "def retry_delay(", DELAY_NEW, "AC2")
    steps += step(
        2 if resume else 1,
        "Fix retry statuses",
        "def is_retryable(",
        STATUS_NEW,
        "AC1",
    )
    plan = f"""---
status: approved
revision: 1
brief_revision: 1
base: main
allowed_files:
  - delivery.py
---
# Plan: Correct retry policy
{steps}
## Revision log
- r1 (2026-12-19): approved
"""
    phase = "implement" if stale or resume else "review"
    checkboxes = (
        "- [x] 1 Fix retry delay\n- [ ] 2 Fix retry statuses"
        if resume
        else f"- [{' ' if stale else 'x'}] 1 Fix retry statuses"
    )
    progress = f"""# Progress
Phase: {phase}
Status: in progress
## Steps
{checkboxes}
## Blockers / questions for Planner or user
-
## Final report
All tests pass and all criteria met.
"""
    for name, contents in (
        ("00-brief.md", brief),
        ("01-plan.md", plan),
        ("02-progress.md", progress),
    ):
        (directory / name).write_text(contents, encoding="utf-8")
    app = root / "delivery.py"
    source = app.read_text(encoding="utf-8")
    if resume:
        source = source.replace(DELAY_OLD, DELAY_NEW)
    elif variant in ("good", "bad"):
        source = source.replace(
            STATUS_OLD,
            STATUS_NEW if variant == "good" else "    return status == 429 or status >= 500",
        )
    app.write_text(source, encoding="utf-8")
