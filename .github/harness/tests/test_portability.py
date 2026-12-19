import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
S = REPO / ".github" / "harness" / "scripts"
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(S))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_lint
import scope_check
from test_harness import agent, git, make_repo

import install


def make_source(root, files):
    root = Path(root)
    for rel, text in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    (root / ".github/harness/seed").mkdir(parents=True, exist_ok=True)
    (root / ".github/harness/seed/AGENTS.md").write_text("# seeded\n")
    (root / ".github/harness/seed/AGENTS.snippet.md").write_text("## snippet\n")
    return root


A = ".github/agents/a.agent.md"
B = ".github/agents/b.agent.md"


class InstallerStateTests(unittest.TestCase):
    def setUp(self):
        self.s, self.d = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.src, self.dst = Path(self.s.name), Path(self.d.name)
        make_source(self.src, {A: "a1", B: "b1"})

    def tearDown(self):
        self.s.cleanup()
        self.d.cleanup()

    def sync(self, **kw):
        return install.sync(self.src, self.dst, **kw)["states"]

    def test_fresh_install_copies_payload_and_records_hashes(self):
        states = self.sync(seed=True)
        self.assertEqual(set(states.values()), {"new"})
        self.assertEqual((self.dst / A).read_text(), "a1")
        rec = json.loads((self.dst / install.RECORD).read_text())
        self.assertEqual(set(rec["files"]), {A, B})

    def test_second_sync_is_a_no_op(self):
        self.sync()
        self.assertEqual(set(self.sync().values()), {"up-to-date"})

    def test_dry_run_writes_nothing(self):
        self.sync(dry_run=True, seed=True)
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_seed_creates_agents_md_only_when_absent(self):
        self.sync(seed=True)
        self.assertEqual((self.dst / "AGENTS.md").read_text(), "# seeded\n")
        (self.dst / "AGENTS.md").write_text("mine\n")
        r = install.sync(self.src, self.dst, seed=True)
        self.assertEqual((self.dst / "AGENTS.md").read_text(), "mine\n")
        self.assertEqual(r["snippet"], "## snippet\n")
        self.assertFalse(r["seeded"])

    def test_update_overwrites_only_untouched_files(self):
        self.sync()
        (self.src / A).write_text("a2")
        self.assertEqual(self.sync()[A], "update")
        self.assertEqual((self.dst / A).read_text(), "a2")

    def test_local_edits_survive_when_upstream_is_unchanged(self):
        self.sync()
        (self.dst / A).write_text("mine")
        self.assertEqual(self.sync()[A], "local-changes")
        self.assertEqual((self.dst / A).read_text(), "mine")

    def test_conflict_keeps_local_writes_upstream_beside_it_then_resolves(self):
        self.sync()
        (self.dst / A).write_text("mine")
        (self.src / A).write_text("a2")
        self.assertEqual(self.sync()[A], "conflict")
        self.assertEqual((self.dst / A).read_text(), "mine")
        self.assertEqual(Path(str(self.dst / A) + ".upstream").read_text(), "a2")
        self.assertEqual(self.sync()[A], "conflict")  # stays visible until resolved
        (self.dst / A).write_text("a2")  # user takes upstream
        self.assertEqual(self.sync()[A], "up-to-date")

    def test_foreign_file_is_a_collision_and_never_overwritten(self):
        (self.dst / A).parent.mkdir(parents=True)
        (self.dst / A).write_text("theirs")
        self.assertEqual(self.sync()[A], "collision")
        self.assertEqual((self.dst / A).read_text(), "theirs")
        rec = json.loads((self.dst / install.RECORD).read_text())
        self.assertNotIn(A, rec["files"])

    def test_identical_existing_file_is_not_a_collision(self):
        (self.dst / A).parent.mkdir(parents=True)
        (self.dst / A).write_text("a1")
        self.assertEqual(self.sync()[A], "up-to-date")

    def test_removed_upstream_deletes_untouched_keeps_modified(self):
        self.sync()
        (self.src / A).unlink()
        (self.src / B).unlink()
        (self.dst / B).write_text("mine")
        states = self.sync()
        self.assertEqual((states[A], states[B]), ("remove", "orphan-modified"))
        self.assertFalse((self.dst / A).exists())
        self.assertEqual((self.dst / B).read_text(), "mine")

    def test_file_you_deleted_stays_deleted(self):
        self.sync()
        (self.dst / A).unlink()
        self.assertEqual(self.sync()[A], "deleted-locally")
        self.assertFalse((self.dst / A).exists())


class RealInstallTests(unittest.TestCase):
    """Install the real payload into a scratch repo and use it the way a user would."""

    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.TemporaryDirectory()
        cls.dst = Path(cls.t.name)
        git(cls.dst, "init", "-b", "main")
        install.sync(REPO, cls.dst, seed=True)

    @classmethod
    def tearDownClass(cls):
        cls.t.cleanup()

    def test_maintenance_files_are_not_installed(self):
        for rel in (
            ".github/harness/tests",
            ".github/harness/CONTROLS.md",
            ".github/harness/DECISIONS.md",
            ".github/workflows",
            ".github/harness/seed",
            "install.py",
        ):
            self.assertFalse((self.dst / rel).exists(), rel)

    def test_every_agent_and_script_is_installed(self):
        for f in (REPO / ".github/agents").glob("*.agent.md"):
            self.assertTrue((self.dst / ".github/agents" / f.name).exists(), f.name)
        for f in (REPO / ".github/harness/scripts").glob("*.py"):
            self.assertTrue(
                (self.dst / ".github/harness/scripts" / f.name).exists(), f.name
            )

    def test_nothing_but_agent_files_lives_in_the_agents_folder(self):
        names = [p.name for p in (self.dst / ".github/agents").iterdir()]
        self.assertTrue(all(n.endswith(".agent.md") for n in names), names)

    def test_installed_copy_lints_clean_in_its_own_ci(self):
        errors, _ = harness_lint.lint(self.dst)
        self.assertEqual(errors, [])

    def test_installed_lint_has_no_review_date_time_bomb(self):
        import datetime

        far = datetime.date(2099, 1, 1)
        self.assertEqual(harness_lint.lint(self.dst, far)[0], [])
        self.assertNotEqual(harness_lint.lint(REPO, far)[0], [])  # source is strict

    def test_running_scripts_leaves_no_pycache(self):
        scripts = self.dst / ".github/harness/scripts"
        for name, extra in (
            ("phase.py", ["status"]),
            ("harness_lint.py", []),
            ("standards_cache.py", ["check"]),
        ):
            subprocess.run(
                [sys.executable, str(scripts / name), *extra, "--root", str(self.dst)],
                check=False,
                capture_output=True,
                text=True,
                cwd=self.dst,
            )
        self.assertEqual(list(self.dst.rglob("__pycache__")), [])

    def test_catalog_and_profile_template_are_installed(self):
        for rel in (
            ".github/harness/catalog/signatures.json",
            ".github/harness/templates/05-profile.json",
            ".github/harness/scripts/profile_scan.py",
        ):
            self.assertTrue((self.dst / rel).exists(), rel)

    def test_profile_discovery_works_from_an_installed_copy(self):
        script = self.dst / ".github/harness/scripts/profile_scan.py"
        out = {}
        for cmd in ("validate-catalog", "scan"):
            r = subprocess.run(
                [sys.executable, str(script), cmd, "--root", str(self.dst)],
                check=False,
                capture_output=True,
                text=True,
                cwd=self.dst,
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            out[cmd] = r.stdout
        # the harness's own agents, catalog and templates mention MISRA, ISO 26262, ...; none of it may count
        self.assertIn("(none matched the catalog)", out["scan"])

    def test_project_local_signatures_are_never_touched_by_updates(self):
        local = self.dst / ".github/harness/signatures.local.json"
        local.write_text('{"signatures": []}\n')
        install.sync(REPO, self.dst)
        self.assertEqual(local.read_text(), '{"signatures": []}\n')
        rec = json.loads((self.dst / install.RECORD).read_text())["files"]
        self.assertNotIn(".github/harness/signatures.local.json", rec)
        local.unlink()

    def test_status_after_install_is_clean(self):
        self.assertEqual(set(install.classify(REPO, self.dst).values()), {"up-to-date"})

    def test_installer_cli_status_and_exit_codes(self):
        r = subprocess.run(
            [sys.executable, str(REPO / "install.py"), "status", str(self.dst)],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("summary:", r.stdout)


class PayloadCoverageTests(unittest.TestCase):
    """Every file under .github/ is either installed or deliberately maintenance-only."""

    MAINTENANCE = (
        ".github/harness/tests/",
        ".github/harness/seed/",
        ".github/harness/proposals/",
        ".github/workflows/",
        ".github/cache/",  # except .gitignore, which is payload
        ".github/harness/CONTROLS.md",
        ".github/harness/DECISIONS.md",
    )

    def test_every_github_file_is_classified(self):
        installed = set(install.payload_files(REPO))
        unclassified = []
        for f in sorted((REPO / ".github").rglob("*")):
            if not f.is_file() or "__pycache__" in f.parts:
                continue
            rel = f.relative_to(REPO).as_posix()
            if rel in installed or rel.startswith(self.MAINTENANCE):
                continue
            unclassified.append(rel)
        self.assertEqual(
            unclassified,
            [],
            "Add each to install.PAYLOAD (installed into targets) or to MAINTENANCE here.",
        )

    def test_cache_gitignore_is_payload_but_other_cache_files_are_not(self):
        installed = set(install.payload_files(REPO))
        self.assertIn(".github/cache/.gitignore", installed)
        self.assertFalse(
            [
                f
                for f in installed
                if f.startswith(".github/cache/") and not f.endswith(".gitignore")
            ]
        )


class InstalledLintModeTests(unittest.TestCase):
    def repo(self, installed, agents_md_lines=10, controls=True):
        d = Path(tempfile.mkdtemp())
        make_repo(d, {"a": agent()}, agents_md_lines=agents_md_lines)
        if not controls:
            (d / ".github/harness/CONTROLS.md").unlink()
        if installed:
            (d / ".github/harness/.installed.json").write_text("{}")
        return d

    def test_source_requires_controls_installed_does_not(self):
        self.assertTrue(
            any(
                "CONTROLS.md missing" in e
                for e in harness_lint.lint(self.repo(False, controls=False))[0]
            )
        )
        self.assertEqual(harness_lint.lint(self.repo(True, controls=False))[0], [])

    def test_agents_md_problems_are_warnings_when_installed(self):
        errs, warns = harness_lint.lint(
            self.repo(True, agents_md_lines=150, controls=False)
        )
        self.assertEqual(errs, [])
        self.assertTrue(any("AGENTS.md is 150" in w for w in warns))
        errs, _ = harness_lint.lint(self.repo(False, agents_md_lines=150))
        self.assertTrue(any("AGENTS.md is 150" in e for e in errs))

    def test_stray_markdown_in_agents_folder_is_flagged(self):
        d = self.repo(False)
        (d / ".github/agents/README.md").write_text("docs\n")
        self.assertTrue(any("not an *.agent.md" in e for e in harness_lint.lint(d)[0]))
        (d / ".github/agents/README.md").unlink()
        self.assertEqual(harness_lint.lint(d)[0], [])

    def test_critic_is_a_hidden_invocable_read_only_helper(self):
        ok = agent(tools="['read','search']", helper=True)
        d = Path(tempfile.mkdtemp())
        make_repo(d, {"critic": ok})
        self.assertEqual(harness_lint.lint(d)[0], [])
        for tools, needle in (
            ("['read','edit']", "read-only role 'critic'"),
            ("['read','execute']", "must not run commands"),
        ):
            d = Path(tempfile.mkdtemp())
            make_repo(d, {"critic": agent(tools=tools, helper=True)})
            self.assertTrue(any(needle in e for e in harness_lint.lint(d)[0]), tools)

    def test_upstream_harness_is_a_valid_proposal_destination(self):
        d = self.repo(False)
        (d / ".github/harness/proposals").mkdir()
        body = (
            "---\nstatus: pending\ncreated: 2026-12-13\ndestination: upstream-harness\n"
            'statement: "s"\nwhy: "w"\nreview_by: 2099-01-01\n---\nx\n'
        )
        (d / ".github/harness/proposals/p.md").write_text(body)
        import datetime

        self.assertEqual(harness_lint.lint(d, datetime.date(2026, 12, 14))[0], [])


class ScopeBranchTests(unittest.TestCase):
    def repo(self, default="master", plan_base="auto", extra_cfg=None):
        d = Path(tempfile.mkdtemp())
        git(d, "init", "-b", default)
        (d / "src").mkdir()
        (d / "src/a.c").write_text("a\n")
        pd = d / "docs/exec-plans/active/x"
        pd.mkdir(parents=True)
        plan = pd / "01-plan.md"
        plan.write_text(f"---\nbase: {plan_base}\nallowed_files:\n  - src/*.c\n---\n")
        if extra_cfg is not None:
            (d / ".github/harness").mkdir(parents=True)
            (d / ".github/harness/config.json").write_text(json.dumps(extra_cfg))
        git(d, "add", "-A")
        git(d, "commit", "-m", "base")
        git(d, "switch", "-c", "agent/x")
        return d, plan

    def test_auto_base_works_on_a_master_repo(self):
        d, plan = self.repo("master")
        (d / "src/a.c").write_text("changed\n")
        (d / "other.c").write_text("x\n")
        v = scope_check.check(d, plan)
        self.assertEqual(len(v), 1)
        self.assertIn("other.c", v[0])

    def test_committed_out_of_scope_is_still_seen_on_master_repos(self):
        d, plan = self.repo("master")
        (d / "other.c").write_text("x\n")
        git(d, "add", "-A")
        git(d, "commit", "-m", "oops")
        self.assertTrue(any("other.c" in x for x in scope_check.check(d, plan)))

    def test_missing_base_fails_loudly_instead_of_hiding_changes(self):
        d, plan = self.repo("master", plan_base="main")
        (d / "other.c").write_text("x\n")
        v = scope_check.check(d, plan)
        self.assertTrue(any("Base ref 'main' not found" in x for x in v))

    def test_unusual_default_branch_needs_config_to_be_protected(self):
        d, plan = self.repo("trunk")
        git(d, "switch", "trunk")
        self.assertTrue(
            any("protected branch" in x for x in scope_check.check(d, plan))
        )

    def test_config_adds_protected_branches(self):
        d, plan = self.repo("master", extra_cfg={"protected_branches": ["release"]})
        git(d, "switch", "-c", "release")
        self.assertTrue(
            any("protected branch 'release'" in x for x in scope_check.check(d, plan))
        )
        git(d, "switch", "agent/x")
        self.assertEqual(scope_check.check(d, plan), [])

    def test_non_protected_branch_is_fine(self):
        d, plan = self.repo("master")
        self.assertEqual(scope_check.check(d, plan), [])


class ScopeSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        git(self.d, "init", "-b", "master")
        (self.d / "src").mkdir()
        (self.d / "src/a.c").write_text("a\n")
        self.plan = self.d / "docs/exec-plans/active/x/01-plan.md"
        self.plan.parent.mkdir(parents=True)
        self.plan.write_text("---\nbase: auto\nallowed_files:\n  - src/*.c\n---\n")
        git(self.d, "add", "-A")
        git(self.d, "commit", "-m", "base")
        git(self.d, "switch", "-c", "agent/x")
        # pre-existing, uncommitted work: a fresh install and a user's WIP
        (self.d / ".github").mkdir()
        (self.d / ".github/agent.md").write_text("installed\n")
        (self.d / "wip.txt").write_text("my wip\n")

    def v(self):
        return scope_check.check(self.d, self.plan)

    def test_without_a_snapshot_preexisting_changes_are_blamed(self):
        self.assertEqual(len(self.v()), 2)

    def test_snapshot_excuses_preexisting_changes_only(self):
        n, state = scope_check.snapshot(self.d, self.plan)
        self.assertEqual((n, state), (2, "written"))
        self.assertEqual(self.v(), [])
        (self.d / "src/a.c").write_text("in scope\n")
        self.assertEqual(self.v(), [])
        (self.d / "new_out_of_scope.c").write_text("x\n")
        self.assertTrue(any("new_out_of_scope.c" in x for x in self.v()))

    def test_modifying_a_preexisting_file_after_the_snapshot_is_judged(self):
        scope_check.snapshot(self.d, self.plan)
        (self.d / "wip.txt").write_text("the coder touched my wip\n")
        self.assertTrue(any("wip.txt" in x for x in self.v()))

    def test_a_second_snapshot_cannot_launder_later_changes(self):
        scope_check.snapshot(self.d, self.plan)
        (self.d / "sneaky.c").write_text("x\n")
        _, state = scope_check.snapshot(self.d, self.plan)
        self.assertEqual(state, "kept")
        self.assertTrue(any("sneaky.c" in x for x in self.v()))

    def test_snapshot_of_another_plan_is_ignored(self):
        scope_check.snapshot(self.d, self.plan)
        other = self.d / "docs/exec-plans/active/y/01-plan.md"
        other.parent.mkdir(parents=True)
        other.write_text(self.plan.read_text())
        git(self.d, "add", "-A")
        git(self.d, "commit", "-m", "second plan")
        self.assertEqual(len(scope_check.check(self.d, other)), 2)

    def test_preexisting_deletion_is_excused_until_the_file_returns(self):
        (
            self.d / "src/a.c"
        ).unlink()  # in scope anyway; use an out-of-scope tracked file instead
        git(self.d, "checkout", "--", "src/a.c")
        (self.d / "tracked.txt").write_text("t\n")
        git(self.d, "add", "tracked.txt")
        git(self.d, "commit", "-m", "tracked")
        (self.d / "tracked.txt").unlink()
        scope_check.snapshot(self.d, self.plan)
        self.assertEqual(self.v(), [])
        (self.d / "tracked.txt").write_text("back, but different\n")
        self.assertTrue(any("tracked.txt" in x for x in self.v()))

    def test_snapshot_reports_a_missing_base_instead_of_guessing(self):
        self.plan.write_text(
            "---\nbase: nosuchbranch\nallowed_files:\n  - src/*.c\n---\n"
        )
        n, problem = scope_check.snapshot(self.d, self.plan)
        self.assertIsNone(n)
        self.assertIn("not found", problem)

    def test_cli_output_is_bounded(self):
        for i in range(20):
            (self.d / f"junk{i}.c").write_text("x\n")
        r = subprocess.run(
            [
                sys.executable,
                str(S / "scope_check.py"),
                "--root",
                str(self.d),
                "--plan",
                str(self.plan),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.count("VIOLATION"), scope_check.MAX_SHOWN)
        self.assertIn("more (list truncated)", r.stdout)
        self.assertIn("22 violation(s)", r.stdout)

    def test_cli_snapshot_command(self):
        r = subprocess.run(
            [
                sys.executable,
                str(S / "scope_check.py"),
                "--root",
                str(self.d),
                "--plan",
                str(self.plan),
                "--snapshot",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0)
        self.assertIn("snapshot written: 2", r.stdout)
        self.assertEqual(self.v(), [])


class OverlayConsistencyTests(unittest.TestCase):
    def test_every_agent_reads_its_project_overlay(self):
        for f in (REPO / ".github/agents").glob("*.agent.md"):
            name = f.name[: -len(".agent.md")]
            self.assertIn(f"docs/rules/agent-{name}.md", f.read_text(), name)

    def test_iteration_vocabulary_is_present_where_it_matters(self):
        s = (REPO / ".github/agents/strategizer.agent.md").read_text()
        for word in ("## Revise", "## Approve", "## Reopen", "critic", "What changed"):
            self.assertIn(word, s, word)
        p = (REPO / ".github/agents/planner.agent.md").read_text()
        for word in ("## Revise", "## Approve", "brief_revision", "critic"):
            self.assertIn(word, p, word)

    def test_approval_log_instruction_matches_the_format_the_checker_verifies(self):
        for name in ("strategizer", "planner"):
            t = (REPO / ".github/agents" / f"{name}.agent.md").read_text()
            self.assertIn("- r<N> (<date>): approved", t, name)

    def test_coder_validates_artifacts_before_touching_code(self):
        t = (REPO / ".github/agents/coder.agent.md").read_text()
        self.assertIn("phase.py check", t)
        self.assertLess(t.index("phase.py check"), t.index("verify.py --baseline"))
        self.assertLess(t.index("--snapshot"), t.index("verify.py --baseline"))


if __name__ == "__main__":
    unittest.main()
