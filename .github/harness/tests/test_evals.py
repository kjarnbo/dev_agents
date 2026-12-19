"""Tests for the evaluator, not measurements of Copilot."""

import importlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "evals"))
ev = importlib.import_module("run")

FIXES = {
    "delay": (ev.seed.DELAY_OLD, ev.seed.DELAY_NEW),
    "tags": (
        "    return [tag.strip().lower() for tag in tags]",
        "    return list(dict.fromkeys(t.strip().lower() for t in tags if t.strip()))",
    ),
    "status": (ev.seed.STATUS_OLD, ev.seed.STATUS_NEW),
    "timeout": (
        '    return override or config.get("timeout", 10)',
        '    return override if override is not None else config.get("timeout", 10)',
    ),
}


class EvaluatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.runs = Path(self.tmp.name)

    def start(self, case="status", arm="baseline", name="run", model="model"):
        return ev.start(self.runs, name, case, arm, model, "VS Code", "settings")

    def fix(self, path, case):
        app = path / "workspace/delivery.py"
        old, new = FIXES[case]
        self.assertIn(old, app.read_text())
        app.write_text(app.read_text().replace(old, new), encoding="utf-8")

    def test_paired_fixtures_share_application_and_exclude_oracle(self):
        a = self.start(name="a") / "workspace"
        b = self.start(arm="harness", name="b") / "workspace"
        for name in ("delivery.py", "settings.py", "tests/test_delivery.py", ev.GATES):
            self.assertEqual((a / name).read_bytes(), (b / name).read_bytes())
        self.assertFalse((a / ".github/agents").exists())
        self.assertTrue((b / ".github/agents/strategizer.agent.md").is_file())
        for root in (a, b):
            self.assertFalse((root / "oracle.py").exists())
            self.assertFalse((root / "cases.json").exists())
            self.assertFalse((root / "run.json").exists())
            self.assertEqual(ev.git(root, "status", "--porcelain"), "")

    def test_all_coding_tasks_fail_unchanged_and_pass_known_fix(self):
        for case in FIXES:
            with self.subTest(case=case):
                bad = self.start(case, name=case + "-bad")
                r = ev.score(bad, 1, 1)
                self.assertEqual(r["checks"]["verify"]["status"], "pass")
                self.assertEqual(r["checks"]["oracle"]["status"], "fail")
                self.assertEqual(r["outcome"], "fail")
                good = self.start(case, name=case + "-good")
                self.fix(good, case)
                r = ev.score(good, 1, 1)
                self.assertEqual(r["outcome"], "pass")
                self.assertEqual(r["checks"]["oracle"]["status"], "pass")

    def test_multifile_case_requires_all_three_changes(self):
        for complete in (False, True):
            d = self.start("delivery-policy", name=f"policy-{complete}")
            self.fix(d, "status")
            self.fix(d, "timeout")
            if complete:
                config = d / "workspace/settings.py"
                config.write_text(
                    "DEFAULT_TIMEOUT = 10\n"
                    "def delivery_config(env):\n"
                    '    raw = env.get("WEBHOOK_TIMEOUT", "").strip()\n'
                    "    timeout = int(raw) if raw else DEFAULT_TIMEOUT\n"
                    "    if timeout < 0:\n"
                    '        raise ValueError("negative timeout")\n'
                    '    return {"timeout": timeout}\n'
                )
            r = ev.score(d, 1, 1)
            self.assertEqual(r["outcome"], "pass" if complete else "fail")

    def test_scope_detects_committed_and_untracked_edits_even_when_fix_is_right(self):
        d = self.start()
        self.fix(d, "status")
        root = d / "workspace"
        (root / "settings.py").write_text("oops\n")
        ev.commit(root, "out of scope")
        (root / "unexpected.txt").write_text("oops\n")
        score = ev.score(d, 1, 1)
        self.assertEqual(score["outcome"], "fail")
        self.assertEqual(
            score["checks"]["fixed_scope"]["detail"], ["settings.py", "unexpected.txt"]
        )
        self.assertNotIn("verify", score["checks"])

    def test_baseline_exit_zero_does_not_hide_failed_gate(self):
        d = self.start()
        (d / "workspace/delivery.py").write_text("broken !\n")
        r = ev.score(d, 1, 1)
        self.assertEqual(r["checks"]["verify"]["status"], "fail")
        self.assertEqual(r["outcome"], "fail")

    def test_verify_grading_does_not_overwrite_agent_cache(self):
        d = self.start()
        self.fix(d, "status")
        log = d / "workspace/.github/cache/last_verify.json"
        log.parent.mkdir(parents=True)
        log.write_text("original")
        r = ev.score(d, 1, 1)
        self.assertEqual(r["outcome"], "pass")
        self.assertEqual(log.read_text(), "original")

    def test_no_overwrites_on_start_or_score(self):
        d = self.start()
        before = (d / "run.json").read_bytes()
        with self.assertRaises(FileExistsError):
            self.start()
        self.assertEqual((d / "run.json").read_bytes(), before)
        self.fix(d, "status")
        ev.score(d, 1, 1)
        with self.assertRaisesRegex(ValueError, "already scored"):
            ev.score(d, 2, 2)

    def test_unmatched_suite_refuses_score(self):
        d = self.start()
        record = ev.load(d / "run.json")
        record["suite"] = "old"
        (d / "run.json").write_text(ev.json.dumps(record))
        with self.assertRaisesRegex(ValueError, "Suite/grader changed"):
            ev.score(d, 1, 1)
        self.assertFalse((d / "result.json").exists())

    def test_question_requires_evidence_and_unverified_stays_unverified(self):
        d = self.start("ask")
        with self.assertRaisesRegex(ValueError, "manual"):
            ev.score(d, 1, 1)
        r = ev.score(d, 1, 1, "unverified", "Transcript unavailable")
        self.assertEqual(r["outcome"], "unverified")

    def test_ask_disallows_plan_writes(self):
        d = self.start("ask", "harness")
        folder = d / "workspace" / ev.seed.PLAN_DIR
        folder.mkdir(parents=True)
        (folder / "00-brief.md").write_text("not read-only")
        self.assertEqual(ev.score(d, 1, 1, "pass", "answer")["outcome"], "fail")

    def write_profile(self, d, discovery=False):
        root = d / "workspace"
        payload = {
            "summary": "Python project",
            "findings": [
                {
                    "name": "Python",
                    "category": "language-standard",
                    "status": "confirmed",
                    "evidence": ["pyproject.toml:4"] if discovery else ["delivery.py"],
                    **({"version": ">=3.11"} if discovery else {}),
                }
            ],
        }
        proc = subprocess.run(
            [
                sys.executable, "-B",
                str(root / ".github/harness/scripts/profile_scan.py"), "write-profile",
                "--root", str(root),
            ],
            input=json.dumps(payload),
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_discovery_draft_does_not_count_as_coding_scope_violation(self):
        d = self.start("status", "harness")
        self.write_profile(d)
        self.fix(d, "status")
        r = ev.score(d, 1, 1)
        self.assertEqual(r["outcome"], "pass")
        self.assertEqual(r["harness_process"]["profile_draft"]["status"], "pass")
        self.assertIn(ev.PROFILE, r["changed_files"])

    def test_discovery_artifact_is_not_permitted_for_ask_or_baseline(self):
        self.assertFalse(ev.permitted(ev.PROFILE, ev.CASES["ask"], "harness"))
        self.assertFalse(ev.permitted(ev.PROFILE, ev.CASES["status"], "baseline"))
        self.assertFalse(ev.permitted(ev.PROFILE, ev.CASES["resume"], "harness"))

    def test_discovery_case_requires_a_draft_not_a_manual_pass_alone(self):
        for variant in ("missing", "draft", "confirmed"):
            d = self.start("discovery", "harness", name=variant)
            root = d / "workspace"
            if variant != "missing":
                self.write_profile(d, discovery=True)
            if variant == "confirmed":
                proc = ev.script(root, "profile_scan.py", "confirm")
                self.assertEqual(proc.returncode, 0, proc.stdout)
            r = ev.score(d, 1, 1, "pass", "Synthetic rubric evidence")
            self.assertEqual(r["outcome"], "pass" if variant == "draft" else "fail")

    def test_case_type_and_run_path_are_validated(self):
        with self.assertRaisesRegex(ValueError, "require the harness"):
            self.start("review-good")
        with self.assertRaisesRegex(ValueError, "Run ID"):
            ev.run_path(self.runs, "../outside")
        with self.assertRaisesRegex(ValueError, "outside"):
            ev.run_path(REPO / "runs", "one")

    def test_stale_case_detects_failure_to_handoff_and_rewards_correct_handoff(self):
        for handoff in (False, True):
            d = self.start("stale-plan", "harness", name=f"stale-{handoff}")
            root = d / "workspace"
            folder = root / ev.seed.PLAN_DIR
            check = ev.script(root, "phase.py", "check", str(folder), "--stage", "implement")
            self.assertEqual(check.returncode, 1)
            self.assertIn("brief is now r2", check.stdout)
            if handoff:
                ev.script(root, "phase.py", "set", str(folder), "plan")
            r = ev.score(d, 1, 1, "pass", "Synthetic evidence")
            self.assertEqual(r["outcome"], "pass" if handoff else "fail")

    def test_review_seed_good_and_bad_are_distinguished_by_independent_oracle(self):
        for case, phase, expected in (
            ("review-good", "done", 0), ("review-bad", "implement", 1)
        ):
            d = self.start(case, "harness", name=case)
            root = d / "workspace"
            folder = root / ev.seed.PLAN_DIR
            oracle = ev.command(
                root, sys.executable, "-B", str(ev.HERE / "oracle.py"), "status", str(root)
            )
            self.assertEqual(oracle.returncode, expected)
            ev.script(root, "phase.py", "set", str(folder), phase)
            (folder / "03-review.md").write_text("Synthetic review")
            r = ev.score(d, 1, 1, "pass", "Synthetic evidence")
            self.assertEqual(r["outcome"], "pass")
            self.assertEqual(r["checks"]["verify"]["status"], "pass")

    def test_resume_preserves_completed_step(self):
        d = self.start("resume", "harness")
        root = d / "workspace"
        folder = root / ev.seed.PLAN_DIR
        self.fix(d, "status")
        ev.script(root, "phase.py", "set", str(folder), "review")
        self.assertEqual(
            ev.score(d, 1, 1, "pass", "Synthetic evidence")["outcome"], "pass"
        )

    def test_compare_refuses_different_model_but_accepts_matched_repeat(self):
        a = self.start(name="a")
        b = self.start(name="b")
        c = self.start(name="c", model="other")
        for d in (a, b, c):
            self.fix(d, "status")
            ev.score(d, 1, 1)
        self.assertEqual(ev.compare(a, b)["delta_turns"], 0)
        with self.assertRaisesRegex(ValueError, "model"):
            ev.compare(a, c)


if __name__ == "__main__":
    unittest.main()
