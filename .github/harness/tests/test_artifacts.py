import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
S = REPO / ".github" / "harness" / "scripts"
sys.path.insert(0, str(S))
import artifact_check

BRIEF = """---
status: draft
revision: 1
---
# Brief: Add retry
## Goal
Retry failed sends.
## Requirements
- R1: Retry up to 3 times.
## Acceptance criteria
- [ ] AC1: A failed send is retried 3 times — verify: `make test-retry` passes
- [ ] AC2: Retries are logged — verify: log contains `retry 1/3`
## Non-goals
- No backoff tuning.
## Open questions
- [x] Q1: Which operations? (recommended: sends only)
## Assumptions
- A1: Sends are idempotent.
## Revision log
- r1 (2026-12-13): initial draft
"""

PLAN = """---
status: draft
revision: 1
brief_revision: 1
base: auto
allowed_files:
  - src/*.c
  - tests/**
---
# Plan: Add retry
## Step 1: Add retry loop
- **File**: `src/send.c`
- **Anchor**: `int send_frame(`
- **Change**: insert after
```c
retry();
```
- **Covers**: AC1
- **Check**: `make test-retry` expects pass
- **Commit**: `step 1: add retry loop`

## Step 2: Log retries
- **File**: `tests/test_send.c`
- **Anchor**: `void test_send(`
- **Change**: insert after
- **Covers**: AC2
- **Check**: `make test` expects pass
- **Commit**: `step 2: log retries`

## Revision log
- r1 (2026-12-13): initial draft
"""


def brief_errors(text):
    return artifact_check.check_brief(text)[0]


def plan_errors(text, brief=BRIEF):
    _, _, meta, ids = artifact_check.check_brief(brief)
    return artifact_check.check_plan(text, meta, ids)


def approve(text, rev=1):
    return text.replace("status: draft", "status: approved") + (
        f"- r{rev} (2026-12-14): approved\n"
    )


class BriefTests(unittest.TestCase):
    def test_valid_brief_passes(self):
        self.assertEqual(brief_errors(BRIEF), [])

    def test_raw_template_is_rejected_for_placeholders(self):
        tpl = (REPO / ".github/harness/templates/00-brief.md").read_text()
        errs = brief_errors(tpl)
        self.assertTrue(any("unfilled placeholder" in e for e in errs))

    def test_each_missing_section_is_reported(self):
        for name in artifact_check.BRIEF_SECTIONS:
            text = BRIEF.replace(f"## {name}", f"## Renamed {name}")
            self.assertTrue(
                any(f"missing '## {name}'" in e for e in brief_errors(text)), name
            )

    def test_acceptance_criterion_needs_verify(self):
        bad = BRIEF.replace(" — verify: `make test-retry` passes", "")
        self.assertTrue(any("AC1 has no 'verify:" in e for e in brief_errors(bad)))
        self.assertEqual(brief_errors(BRIEF), [])

    def test_duplicate_and_missing_criteria(self):
        dup = BRIEF.replace("AC2:", "AC1:")
        self.assertTrue(any("duplicate AC1" in e for e in brief_errors(dup)))
        none = "\n".join(
            ln for ln in BRIEF.splitlines() if not ln.strip().startswith("- [ ] AC")
        )
        self.assertTrue(any("no acceptance criteria" in e for e in brief_errors(none)))

    def test_vague_word_warns_only_without_a_number_or_command(self):
        vague = BRIEF.replace("A failed send is retried 3 times", "Sending is fast")
        vague = vague.replace(" — verify: `make test-retry` passes", " — verify: ask")
        warns = artifact_check.check_brief(vague)[1]
        self.assertTrue(any("vague word" in w for w in warns))
        fine = vague.replace("Sending is fast", "Sending takes under 50 ms")
        self.assertEqual(artifact_check.check_brief(fine)[1], [])

    def test_bad_status_and_revision(self):
        self.assertTrue(
            any(
                "'status' must be" in e
                for e in brief_errors(BRIEF.replace("draft", "ok"))
            )
        )
        bad = BRIEF.replace("revision: 1", "revision: one")
        self.assertTrue(any("'revision' must be" in e for e in brief_errors(bad)))

    def test_revision_log_must_track_revision(self):
        stale = BRIEF.replace("revision: 1", "revision: 2")
        self.assertTrue(any("latest log entry is r1" in e for e in brief_errors(stale)))
        ok = stale + '- r2 (2026-12-14): added AC2 — because "log them"\n'
        self.assertEqual(brief_errors(ok), [])

    def test_approved_needs_an_approval_log_entry(self):
        no_log = BRIEF.replace("status: draft", "status: approved")
        self.assertTrue(
            any("no log entry says 'approved'" in e for e in brief_errors(no_log))
        )
        self.assertEqual(brief_errors(approve(BRIEF)), [])

    def test_unresolved_open_question_blocks_approval_but_not_a_draft(self):
        open_q = BRIEF.replace("- [x] Q1", "- [ ] Q1")
        self.assertEqual(brief_errors(open_q), [])
        errs = brief_errors(approve(open_q))
        self.assertTrue(any("unresolved open question" in e for e in errs))


class PlanTests(unittest.TestCase):
    def test_valid_plan_passes(self):
        self.assertEqual(plan_errors(PLAN), ([], []))

    def test_stale_brief_revision_is_detected_after_a_brief_revision(self):
        revised = BRIEF.replace("revision: 1", "revision: 2") + "- r2 (d): changed\n"
        errs, _ = plan_errors(PLAN, brief=revised)
        self.assertTrue(
            any("based on brief r1 but the brief is now r2" in e for e in errs)
        )
        current = PLAN.replace("brief_revision: 1", "brief_revision: 2")
        self.assertEqual(plan_errors(current, brief=revised)[0], [])

    def test_each_step_field_is_required(self):
        for field in artifact_check.STEP_FIELDS:
            text = PLAN.replace(f"- **{field}**:", f"- **X{field}**:", 1)
            errs, _ = plan_errors(text)
            self.assertTrue(any(f"missing '**{field}**'" in e for e in errs), field)

    def test_file_must_be_covered_by_allowed_files(self):
        errs, _ = plan_errors(PLAN.replace("`src/send.c`", "`lib/send.c`"))
        self.assertTrue(any("lib/send.c is not covered" in e for e in errs))

    def test_line_number_anchors_are_rejected_symbol_anchors_are_not(self):
        for bad in ("line 42", "src/send.c:42"):
            errs, _ = plan_errors(PLAN.replace("`int send_frame(`", f"`{bad}`"))
            self.assertTrue(any("line number" in e for e in errs), bad)
        ok = PLAN.replace("`int send_frame(`", "`MISRA C:2012 rule 8.4`")
        self.assertEqual(plan_errors(ok)[0], [])

    def test_every_criterion_must_be_covered_and_covers_must_exist(self):
        errs, _ = plan_errors(PLAN.replace("**Covers**: AC2", "**Covers**: AC1"))
        self.assertTrue(any("AC2 is not covered" in e for e in errs))
        errs, _ = plan_errors(PLAN.replace("**Covers**: AC2", "**Covers**: AC9"))
        self.assertTrue(any("AC9, which is not in the brief" in e for e in errs))

    def test_unused_allowed_files_warns_and_empty_fails(self):
        unused = PLAN.replace("  - tests/**\n", "  - tests/**\n  - docs/**\n")
        self.assertTrue(
            any("'docs/**' matches no step" in w for w in plan_errors(unused)[1])
        )
        empty = PLAN.replace(
            "allowed_files:\n  - src/*.c\n  - tests/**\n", "allowed_files:\n"
        )
        self.assertTrue(any("non-empty list" in e for e in plan_errors(empty)[0]))

    def test_raw_plan_template_is_rejected(self):
        tpl = (REPO / ".github/harness/templates/01-plan.md").read_text()
        self.assertTrue(any("placeholder" in e for e in plan_errors(tpl)[0]))


class StageTests(unittest.TestCase):
    def folder(self, brief=BRIEF, plan=None):
        d = Path(tempfile.mkdtemp())
        (d / "00-brief.md").write_text(brief)
        if plan is not None:
            (d / "01-plan.md").write_text(plan)
        return d

    def test_missing_brief(self):
        d = Path(tempfile.mkdtemp())
        self.assertIn(
            "00-brief.md not found", artifact_check.check_folder(d, "brief")[0][0]
        )

    def test_brief_stage_accepts_a_draft(self):
        self.assertEqual(artifact_check.check_folder(self.folder(), "brief")[0], [])

    def test_plan_stage_requires_an_approved_brief(self):
        errs, _ = artifact_check.check_folder(self.folder(), "plan")
        self.assertTrue(any("00-brief.md is not approved" in e for e in errs))
        ok = artifact_check.check_folder(self.folder(approve(BRIEF)), "plan")[0]
        self.assertEqual(ok, [])

    def test_implement_stage_requires_both_approved(self):
        d = self.folder(approve(BRIEF), PLAN)
        errs, _ = artifact_check.check_folder(d, "implement")
        self.assertTrue(any("01-plan.md is not approved" in e for e in errs))
        d = self.folder(approve(BRIEF), approve(PLAN))
        self.assertEqual(artifact_check.check_folder(d, "implement")[0], [])

    def test_implement_stage_without_a_plan(self):
        errs, _ = artifact_check.check_folder(self.folder(approve(BRIEF)), "implement")
        self.assertTrue(any("01-plan.md not found" in e for e in errs))

    def test_reopened_brief_makes_an_approved_plan_stale(self):
        reopened = BRIEF.replace("revision: 1", "revision: 2") + "- r2 (d): reopened\n"
        d = self.folder(reopened, approve(PLAN))
        errs, _ = artifact_check.check_folder(d, "implement")
        self.assertTrue(any("based on brief r1" in e for e in errs))
        self.assertTrue(any("00-brief.md is not approved" in e for e in errs))


class CheckCliTests(unittest.TestCase):
    def run_check(self, root, *args):
        r = subprocess.run(
            [sys.executable, str(S / "phase.py"), "check", *args, "--root", str(root)],
            check=False,
            capture_output=True,
            text=True,
        )
        return r.returncode, r.stdout + r.stderr

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.root = Path(self.t.name)
        self.d = self.root / "docs/exec-plans/active/x"
        self.d.mkdir(parents=True)
        (self.d / "00-brief.md").write_text(BRIEF)

    def tearDown(self):
        self.t.cleanup()

    def test_stage_defaults_from_phase(self):
        (self.d / "02-progress.md").write_text("Phase: brief\n")
        rc, out = self.run_check(self.root, "docs/exec-plans/active/x")
        self.assertEqual(rc, 0)
        self.assertIn("check (brief)", out)
        (self.d / "02-progress.md").write_text("Phase: implement\n")
        rc, out = self.run_check(self.root, "docs/exec-plans/active/x")
        self.assertEqual(rc, 1)
        self.assertIn("check (implement)", out)

    def test_explicit_stage_and_exit_codes(self):
        rc, _ = self.run_check(
            self.root, "docs/exec-plans/active/x", "--stage", "brief"
        )
        self.assertEqual(rc, 0)
        rc, out = self.run_check(
            self.root, "docs/exec-plans/active/x", "--stage", "plan"
        )
        self.assertEqual(rc, 1)
        self.assertIn("ERROR", out)

    def test_folder_outside_plans_is_refused(self):
        rc, _ = self.run_check(self.root, "../elsewhere")
        self.assertNotEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
