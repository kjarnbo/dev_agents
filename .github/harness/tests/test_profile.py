import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
S = REPO / ".github" / "harness" / "scripts"
sys.path.insert(0, str(S))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_lint
import profile_scan as ps
from test_harness import agent, make_repo


def write(root, rel, text="x\n"):
    f = Path(root) / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


def auto_repo():
    """An AUTOSAR-style C project with MISRA via clang-tidy and safety claims only in the README."""
    d = Path(tempfile.mkdtemp())
    write(
        d,
        "config/generated/rte/Rte_Type.h",
        "#ifndef R\n#define RTE_TYPE_H\n#define RTE_AR_RELEASE_MAJOR_VERSION 4\n#endif\n",
    )
    write(
        d,
        "config/ecuc.arxml",
        '<?xml version="1.0"?>\n<AUTOSAR xsi:schemaLocation="http://autosar.org/schema/r4.0 AUTOSAR_00051.xsd">\n</AUTOSAR>\n',
    )
    for m in ("Com", "Dcm", "Nvm"):
        for part in ("Cfg", "Types"):
            write(d, f"src/bsw/{m}_{part}.h", '#include "Std_Types.h"\n')
            write(
                d,
                f"src/bsw/{m}_{part}.c",
                f'#include "{m}_{part}.h"\nvoid {m}_Init(void){{}}\n',
            )
    write(d, "src/Std_Types.h", "#define STD_TYPES_H\n")
    write(d, ".clang-tidy", 'Checks: "misra-*,cert-err33-c"\n')
    write(d, "CMakeLists.txt", "set(CMAKE_C_STANDARD 11)\n")
    write(
        d,
        "README.md",
        "# ECU\nDeveloped according to ISO 26262 (ASIL-B). See IEC 62443 and ISO 14229.\n",
    )
    write(d, "third_party/lib/README.md", "MISRA C:2012 and ISO 26262 in vendor docs\n")
    write(d, "test/test_com.c", "int t(void){return 0;}\n")
    return d


def sig(r, sid):
    return next((s for s in r["signals"] if s["id"] == sid), None)


class CatalogTests(unittest.TestCase):
    def base(self, **over):
        s = {
            "id": "x",
            "name": "X",
            "category": "other",
            "anchors": ["foo"],
            "files": [],
            "content": [r"\bfoo\b"],
            "versions": [],
            "sample": {"text": "a foo b"},
            "negatives": [],
        }
        s.update(over)
        return [s]

    def test_shipped_catalog_is_valid_and_categories_are_known(self):
        sigs = ps.load_catalog()
        self.assertEqual(ps.validate_catalog(sigs), [])
        self.assertGreaterEqual(len(sigs), 50)
        self.assertEqual({s["category"] for s in sigs} - ps.CATEGORIES, set())

    def test_catalog_spans_domains_not_just_automotive(self):
        ids = {s["id"] for s in ps.load_catalog()}
        for want in (
            "autosar-classic",
            "iso-26262",
            "misra-c",
            "django",
            "react",
            "terraform",
            "do-178",
            "iec-62304",
            "ros",
            "gtest",
        ):
            self.assertIn(want, ids)

    def test_valid_entry_passes(self):
        self.assertEqual(ps.validate_catalog(self.base()), [])

    def test_each_defect_is_reported(self):
        cases = {
            "bad regex": self.base(content=["("]),
            "need 'anchors'": self.base(anchors=[]),
            "needs a 'sample'": self.base(sample={}),
            "contains none of its anchors": self.base(sample={"text": "nothing here"}),
            "matches none of its regexes": self.base(
                content=[r"\bbar\b"], sample={"text": "foo"}
            ),
            "negative sample wrongly matches": self.base(negatives=["a foo b"]),
            "needs 'files' or 'content'": self.base(
                content=[], anchors=[], sample={"text": "x"}
            ),
            "sample file matches none": self.base(
                files=["*.zzz"], sample={"file": "a.txt"}
            ),
        }
        for needle, sigs in cases.items():
            self.assertTrue(any(needle in p for p in ps.validate_catalog(sigs)), needle)

    def test_duplicate_ids_reported(self):
        dup = self.base() + self.base()
        self.assertTrue(any("duplicate id" in p for p in ps.validate_catalog(dup)))

    def test_every_shipped_negative_really_is_rejected_by_its_regexes(self):
        # guards against the classic false positives: Basil/ASIL, silent/SIL, certificate/CERT, MISRA C vs C++
        by = {s["id"]: s for s in ps.load_catalog()}
        for sid in ("iso-26262", "iec-61508", "cert-c-cpp", "misra-c", "misra-cpp"):
            self.assertTrue(by[sid]["negatives"], sid)


class KindTests(unittest.TestCase):
    def test_kinds(self):
        want = {
            "CMakeLists.txt": "config",
            "requirements.txt": "config",
            "README.md": "doc",
            "docs/spec.json": "doc",
            "src/a.c": "source",
            ".github/workflows/ci.yml": "config",
            "Dockerfile": "config",
            "logo.png": "other",
            ".clang-tidy": "config",
            "config/x.arxml": "config",
            "notes.txt": "doc",
        }
        for rel, kind in want.items():
            self.assertEqual(ps.kind_of(rel), kind, rel)

    def test_classification_of_paths(self):
        want = {
            "src/a.c": "normal",
            "third_party/x/a.c": "vendored",
            "node_modules/x/a.js": "ignored",
            "config/generated/a.h": "generated",
            ".github/harness/catalog/signatures.json": "ignored",
            ".github/agents/ask.agent.md": "ignored",
            "docs/exec-plans/active/x/00-brief.md": "ignored",
            "docs/rules/project-profile.md": "ignored",
            "docs/rules/naming.md": "normal",
        }
        for rel, cls in want.items():
            self.assertEqual(ps.classify(rel), cls, rel)


class ScanAutosarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = auto_repo()
        cls.r = ps.scan(cls.d)

    def test_autosar_is_strong_with_verbatim_version_tokens(self):
        s = sig(self.r, "autosar-classic")
        self.assertEqual(s["strength"], "strong")
        values = {v["value"] for v in s["versions"]}
        self.assertIn("r4.0", values)
        self.assertIn("AUTOSAR_00051", values)
        self.assertTrue(
            any(v.startswith("RTE_AR_RELEASE_MAJOR_VERSION") for v in values)
        )

    def test_misra_is_strong_only_because_of_tool_config(self):
        self.assertEqual(sig(self.r, "misra-c")["strength"], "strong")
        self.assertEqual(sig(self.r, "cert-c-cpp")["strength"], "strong")

    def test_safety_claims_in_prose_are_weak_not_strong(self):
        for sid in ("iso-26262", "iec-62443"):
            s = sig(self.r, sid)
            self.assertEqual(s["strength"], "weak", sid)
            self.assertEqual(set(s["evidence"]), {"doc"}, sid)
        self.assertEqual(
            [v["value"] for v in sig(self.r, "iso-26262")["versions"]], ["B"]
        )

    def test_unknown_standards_surface_as_references_not_catalog_hits(self):
        toks = {x["token"] for x in self.r["references"]}
        self.assertIn("ISO 14229", toks)
        self.assertNotIn("ISO 26262", toks)  # the catalog already explains it
        self.assertNotIn("IEC 62443", toks)

    def test_structure_conventions(self):
        n = self.r["naming"]
        self.assertGreaterEqual(n["file_styles"]["Upper_Snake"], 0.8)
        self.assertEqual({p for p, _ in n["prefixes"]}, {"Com", "Dcm", "Nvm"})
        self.assertGreaterEqual(n["header_impl_pairing"], 0.8)
        self.assertIn("test", n["test_dirs"])
        self.assertEqual(self.r["hubs"][0]["name"], "Std_Types.h")

    def test_vendored_code_creates_no_evidence_unless_asked(self):
        self.assertEqual(self.r["coverage"]["vendored_dirs"], {"third_party": 1})
        before = sig(self.r, "iso-26262")["evidence"]["doc"]
        after = sig(ps.scan(self.d, include_vendored=True), "iso-26262")["evidence"][
            "doc"
        ]
        self.assertGreater(after, before)

    def test_generated_dirs_count_as_evidence_but_not_as_team_conventions(self):
        top = {t["path"] for t in self.r["layout"]["top"]}
        self.assertNotIn("config/generated", top)
        d = Path(tempfile.mkdtemp())
        write(d, "gen/Rte_Type.h", "#define X_AR_RELEASE_MAJOR_VERSION 4\n")
        write(d, "src/main.c", "int main(void){return 0;}\n")
        r = ps.scan(d)
        self.assertIsNotNone(sig(r, "autosar-classic"))
        self.assertNotIn("gen", {t["path"] for t in r["layout"]["top"]})
        self.assertEqual({x["name"] for x in r["languages"]}, {"C"})

    def test_summary_is_bounded(self):
        self.assertLess(len(ps.summarize(self.r).splitlines()), 70)


class ScanOtherDomainsAndFalsePositiveTests(unittest.TestCase):
    def test_a_web_project_is_not_mistaken_for_automotive(self):
        d = Path(tempfile.mkdtemp())
        write(d, "manage.py", "import django\n")
        write(d, "requirements.txt", "Django==4.2.7\npytest\n")
        write(d, "app/views.py", "from django.http import HttpResponse\n")
        write(d, "package.json", '{"dependencies": {"react": "^18.2.0"}}\n')
        write(d, "main.tf", 'resource "x" "y" {}\n')
        r = ps.scan(d)
        ids = {s["id"] for s in r["signals"]}
        self.assertTrue({"django", "react", "terraform", "pytest"} <= ids)
        self.assertEqual(
            ids & {"autosar-classic", "misra-c", "iso-26262", "iec-61508", "do-178"},
            set(),
        )
        self.assertEqual([v["value"] for v in sig(r, "django")["versions"]], ["4.2.7"])
        self.assertEqual([v["value"] for v in sig(r, "react")["versions"]], ["^18.2.0"])

    def test_look_alike_words_do_not_trigger_standards(self):
        d = Path(tempfile.mkdtemp())
        write(
            d,
            "README.md",
            "Basil the cat had a silent failure and a certificate. Visit the sahara.\n",
        )
        write(d, "basilisk.py", "pass\n")
        self.assertEqual({s["id"] for s in ps.scan(d)["signals"]}, set())

    def test_misra_c_and_cpp_are_told_apart(self):
        d = Path(tempfile.mkdtemp())
        write(d, "README.md", "We follow MISRA C++:2008 only.\n")
        ids = {s["id"] for s in ps.scan(d)["signals"]}
        self.assertEqual(ids & {"misra-c", "misra-cpp"}, {"misra-cpp"})

    def test_harness_and_plan_files_cannot_create_evidence(self):
        d = Path(tempfile.mkdtemp())
        text = "MISRA C:2012 ISO 26262 ASIL-D AUTOSAR DO-178C\n"
        for rel in (
            ".github/harness/catalog/signatures.json",
            ".github/harness/README.md",
            ".github/agents/x.agent.md",
            "docs/exec-plans/active/a/00-brief.md",
            "docs/rules/project-profile.md",
        ):
            write(d, rel, text)
        write(d, "src/main.c", "int main(void){return 0;}\n")
        self.assertEqual(ps.scan(d)["signals"], [])

    def test_non_git_walk_still_sees_github_workflows(self):
        d = Path(tempfile.mkdtemp())
        write(d, ".github/workflows/ci.yml", "run: cppcheck --addon=misra src\n")
        write(
            d, ".git/config", "MISRA C:2012\n"
        )  # real git metadata must stay invisible
        r = ps.scan(d)
        self.assertEqual(sig(r, "cppcheck")["strength"], "strong")
        self.assertEqual(sig(r, "misra-c")["strength"], "strong")
        self.assertEqual(sig(r, "misra-c")["evidence"], {"config": 1})

    def test_deleted_tracked_artifact_is_not_a_signal(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            subprocess.run(["git", "init"], cwd=d, check=True, capture_output=True)
            write(d, "Dockerfile", "FROM scratch\n")
            subprocess.run(
                ["git", "add", "Dockerfile"], cwd=d, check=True, capture_output=True
            )
            self.assertIsNotNone(sig(ps.scan(d), "docker"))
            (d / "Dockerfile").unlink()
            self.assertIsNone(sig(ps.scan(d), "docker"))

    def test_empty_git_listing_does_not_walk_ignored_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            subprocess.run(["git", "init"], cwd=d, check=True, capture_output=True)
            write(d, ".git/info/exclude", "*.md\n")
            write(d, "README.md", "MISRA C:2012\n")
            self.assertEqual(ps.list_files(d), [])
            self.assertEqual(ps.scan(d)["signals"], [])

    def test_symlink_cannot_import_outside_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            d = base / "repo"
            d.mkdir()
            outside = base / "external.txt"
            outside.write_text("Django==4.2.7\n")
            path = d / "requirements.txt"
            try:
                path.symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks are unavailable")
            self.assertEqual(ps.scan(d)["signals"], [])
            payload = variant(evidence=["requirements.txt"], version=None)
            payload["findings"] = payload["findings"][:1]
            self.assertTrue(ps.validate_profile(d, payload))
            path.unlink()
            path.write_text(outside.read_text())
            self.assertIsNotNone(sig(ps.scan(d), "django"))
            self.assertEqual(ps.validate_profile(d, payload), [])

    def test_binary_files_are_not_read(self):
        d = Path(tempfile.mkdtemp())
        (d / "blob.json").write_bytes(b"\x00\x01MISRA C:2012\x00")
        self.assertEqual(ps.scan(d)["signals"], [])

    def test_standard_like_references_ignore_year_like_numbers(self):
        d = Path(tempfile.mkdtemp())
        write(
            d,
            "README.md",
            "See IEEE 754, RFC 2616, IEC 61508-3 and EN 2023 and BS 1999.\n",
        )
        toks = {x["token"] for x in ps.scan(d)["references"]}
        self.assertEqual(toks, {"IEEE 754", "RFC 2616"})

    def test_truncation_is_reported_not_silent(self):
        d = Path(tempfile.mkdtemp())
        for i in range(6):
            write(d, f"f{i}.md", "text\n")
        r = ps.scan(d, max_files=2)
        self.assertTrue(r["coverage"]["truncated"])
        self.assertEqual(r["coverage"]["files_scanned"], 2)
        self.assertIn("TRUNCATED", ps.summarize(r))

    def test_large_local_catalog_summary_is_bounded_and_full_scan_retained(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            write(d, "README.md", "ACME-SAFE\n")
            entries = [
                {
                    "id": f"local-{i}",
                    "name": f"Local {i}",
                    "category": "other",
                    "anchors": ["acme-safe"],
                    "content": ["ACME-SAFE"],
                    "sample": {"text": "ACME-SAFE"},
                }
                for i in range(90)
            ]
            write(d, ps.LOCAL_CATALOG, json.dumps({"signatures": entries}))
            r = ps.scan(d)
            self.assertEqual(len(r["signals"]), 90)
            out = ps.summarize(r)
            self.assertLess(len(out.splitlines()), 70)
            self.assertIn(f"{90 - ps.MAX_SUMMARY_SIGNALS} more signals", out)
            self.assertIn(ps.CACHE, out)

    def test_internal_dependencies_only(self):
        d = Path(tempfile.mkdtemp())
        write(d, "pkg/core.py", "x = 1\n")
        for i in range(3):
            write(d, f"pkg/m{i}.py", "from pkg.core import x\nimport os\nimport json\n")
        names = [h["name"] for h in ps.scan(d)["hubs"]]
        self.assertEqual(names, ["core"])

    def test_project_local_signatures_extend_the_catalog(self):
        d = Path(tempfile.mkdtemp())
        write(d, "README.md", "Built to ACME-SAFE-9 rules.\n")
        self.assertEqual(ps.scan(d)["signals"], [])
        ext = {
            "signatures": [
                {
                    "id": "acme",
                    "name": "ACME safe",
                    "category": "domain",
                    "anchors": ["acme-safe"],
                    "content": [r"ACME-SAFE-(\d+)"],
                    "versions": [r"ACME-SAFE-(\d+)"],
                    "sample": {"text": "ACME-SAFE-9"},
                }
            ]
        }
        write(d, ps.LOCAL_CATALOG, json.dumps(ext))
        s = sig(ps.scan(d), "acme")
        self.assertEqual(s["versions"][0]["value"], "9")


class HashTests(unittest.TestCase):
    def test_hash_ignores_noise_and_reacts_to_real_change(self):
        d = auto_repo()
        h0 = ps.scan(d)["hash"]
        write(
            d,
            "src/bsw/Com_Cfg.c",
            '#include "Com_Cfg.h"\n/* a new comment */\nvoid Com_Init(void){ }\n',
        )
        self.assertEqual(ps.scan(d)["hash"], h0)
        write(d, "Dockerfile", "FROM scratch\n")
        h1 = ps.scan(d)["hash"]
        self.assertNotEqual(h1, h0)
        write(
            d,
            "config/ecuc.arxml",
            '<AUTOSAR xsi:schemaLocation="http://autosar.org/schema/r4.0 AUTOSAR_00052.xsd"/>\n',
        )
        self.assertNotEqual(ps.scan(d)["hash"], h1)


GOOD = {
    "summary": "AUTOSAR Classic C code",
    "findings": [
        {
            "name": "AUTOSAR Classic Platform",
            "category": "framework",
            "status": "confirmed",
            "version": "AUTOSAR_00051",
            "evidence": ["config/ecuc.arxml:2"],
            "implications": ["generated files are not hand-edited"],
        },
        {
            "name": "ISO 26262",
            "category": "safety-standard",
            "status": "claimed",
            "evidence": ["README.md:2"],
        },
        {"name": "Target ASIL", "category": "safety-standard", "status": "unknown"},
    ],
    "structure": {
        "layout": [{"path": "src/bsw/", "role": "modules"}],
        "naming": ["Module_Part files"],
        "tests": "test/",
    },
    "questions": ["Which ASIL?"],
}


def variant(**kw):
    p = json.loads(json.dumps(GOOD))
    p["findings"][0].update(kw)
    return p


class ProfileValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = auto_repo()

    def errs(self, payload):
        return ps.validate_profile(self.d, payload)

    def has(self, payload, needle):
        self.assertTrue(
            any(needle in e for e in self.errs(payload)), (needle, self.errs(payload))
        )

    def test_good_profile_passes(self):
        self.assertEqual(self.errs(GOOD), [])

    def test_shipped_template_stays_valid_against_a_matching_repo(self):
        tpl = json.loads(
            (REPO / ".github/harness/templates/05-profile.json").read_text()
        )
        self.assertEqual(self.errs(tpl), [])

    def test_evidence_must_exist(self):
        self.has(variant(evidence=["nope/missing.h:1"]), "does not exist")
        self.has(variant(evidence=["config/ecuc.arxml:99"]), "fewer than 99 lines")

    def test_dotfiles_and_dot_slash_paths_can_be_cited(self):
        # regression: lstrip("./") used to turn ".clang-tidy" into "clang-tidy"
        ok = {"name": "MISRA C", "category": "coding-standard", "status": "confirmed"}
        for ev in (".clang-tidy:1", ".clang-tidy", "./config/ecuc.arxml:2"):
            p = json.loads(json.dumps(GOOD))
            p["findings"] = [dict(ok, evidence=[ev])]
            self.assertEqual(self.errs(p), [], ev)

    def test_dot_dot_is_not_silently_normalised_into_the_repo(self):
        write(self.d, "outside.txt", "x\n")
        self.has(variant(evidence=["../outside.txt"], version=None), "does not exist")

    def test_evidence_cannot_escape_the_repo(self):
        for ev in ("../outside.txt", "/etc/passwd", "config/../../x"):
            self.has(variant(evidence=[ev]), "does not exist")

    def test_excluded_files_cannot_be_cited_as_evidence(self):
        for rel in (
            ".github/harness/catalog/signatures.json",
            ".github/cache/profile-scan.json",
            "docs/exec-plans/active/x/00-brief.md",
            ps.PROFILE,
        ):
            write(self.d, rel, "AUTOSAR_00051")
            self.has(variant(evidence=[rel]), "excluded from discovery")

    def test_vendored_evidence_requires_explicit_mode(self):
        rel = "third_party/tool/config.json"
        write(self.d, rel, "AUTOSAR_00051")
        payload = variant(evidence=[rel])
        self.has(payload, "excluded from discovery")
        self.assertEqual(ps.validate_profile(self.d, payload, include_vendored=True), [])

    def test_untracked_git_ignored_file_cannot_be_cited(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            subprocess.run(["git", "init"], cwd=d, check=True, capture_output=True)
            write(d, ".gitignore", "evidence.json\n")
            write(d, "evidence.json", "AUTOSAR_00051\n")
            payload = variant(evidence=["evidence.json"])
            payload["findings"] = payload["findings"][:1]
            self.assertTrue(
                any("excluded from discovery" in e for e in ps.validate_profile(d, payload))
            )
            subprocess.run(
                ["git", "add", "-f", "evidence.json"], cwd=d, check=True, capture_output=True
            )
            self.assertEqual(ps.validate_profile(d, payload), [])

    def test_confirmed_needs_more_than_a_document(self):
        self.has(variant(evidence=["README.md:2"], version=None), "not documents alone")
        self.has(variant(evidence=[]), "not documents alone")
        self.assertEqual(
            self.errs(variant(evidence=["src/Std_Types.h"], version=None)), []
        )

    def test_the_user_can_confirm_a_finding(self):
        self.assertEqual(
            self.errs(variant(evidence=['user: "we target ASIL-B"'], version=None)), []
        )

    def test_claimed_needs_some_evidence(self):
        bad = json.loads(json.dumps(GOOD))
        bad["findings"][1]["evidence"] = []
        self.has(bad, "'claimed' needs at least one evidence")

    def test_a_version_must_appear_in_the_cited_evidence(self):
        self.has(variant(version="R20-11"), "does not appear in the cited evidence")
        self.assertEqual(self.errs(variant(version="AUTOSAR_00051")), [])
        # Verbatim means the original case and the actual cited line.
        self.has(variant(version="autosar_00051"), "does not appear in the cited evidence")
        self.has(
            variant(evidence=["config/ecuc.arxml:1"]),
            "does not appear in the cited evidence",
        )

    def test_inferred_needs_a_basis(self):
        self.has(
            variant(status="inferred", version=None, evidence=[]), "needs a 'basis'"
        )
        self.assertEqual(
            self.errs(
                variant(
                    status="inferred",
                    version=None,
                    evidence=[],
                    basis="uses Rte_ naming",
                )
            ),
            [],
        )

    def test_schema_and_caps(self):
        self.has(variant(category="vibes"), "category must be one of")
        self.has(variant(status="sure"), "status must be one of")
        self.has(variant(evidence=["README.md"] * 7), "at most 6 evidence")
        self.has(variant(implications=["x"] * 5), "at most 4 implications")
        self.has(variant(implications=["y" * 161]), "160 chars")
        many = json.loads(json.dumps(GOOD))
        many["findings"] = [
            {"name": f"n{i}", "category": "other", "status": "unknown"}
            for i in range(26)
        ]
        self.has(many, "too many findings")
        self.has({"summary": "", "findings": GOOD["findings"]}, "'summary'")
        self.has({"summary": "s", "findings": []}, "non-empty list")


class ProfileLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.d = auto_repo()

    def cli(self, *args, stdin=""):
        r = subprocess.run(
            [sys.executable, str(S / "profile_scan.py"), *args, "--root", str(self.d)],
            input=stdin,
            check=False,
            capture_output=True,
            text=True,
        )
        return r.returncode, r.stdout + r.stderr

    def profile(self):
        return (self.d / ps.PROFILE).read_text()

    def test_write_confirm_and_lint_round_trip(self):
        self.cli("scan")
        rc, out = self.cli("write-profile", stdin=json.dumps(GOOD))
        self.assertEqual(rc, 0, out)
        self.assertIn("status: draft", self.profile())
        self.assertIn("**[confirmed] AUTOSAR Classic Platform**", self.profile())
        self.assertIn("evidence: config/ecuc.arxml:2", self.profile())
        self.assertEqual(self.cli("confirm")[0], 0)
        self.assertRegex(
            self.profile(), r"status: confirmed\nconfirmed: \d{4}-\d\d-\d\d"
        )
        (
            make_repo(self.d, {"a": agent()})
            if not (self.d / ".github/agents").exists()
            else None
        )
        self.assertEqual(
            [e for e in harness_lint.lint(self.d)[0] if "project-profile" in e], []
        )

    def test_rewriting_a_confirmed_profile_requires_reconfirmation(self):
        self.cli("scan")
        self.cli("write-profile", stdin=json.dumps(GOOD))
        self.cli("confirm")
        self.cli("write-profile", stdin=json.dumps(GOOD))
        self.assertIn("status: draft", self.profile())
        self.assertNotIn("confirmed:", self.profile())

    def test_invalid_profile_writes_nothing_and_exits_2(self):
        rc, out = self.cli("write-profile", stdin=json.dumps(variant(version="R99")))
        self.assertEqual(rc, 2)
        self.assertIn("nothing written", out)
        self.assertFalse((self.d / ps.PROFILE).exists())
        self.assertEqual(self.cli("write-profile", stdin="not json")[0], 2)

    def test_invalid_json_shapes_report_errors_instead_of_tracebacks(self):
        for payload in ([], {"summary": "x", "findings": [42]}, variant(version=42)):
            rc, out = self.cli("write-profile", stdin=json.dumps(payload))
            self.assertEqual(rc, 2)
            self.assertIn("nothing written", out)
            self.assertNotIn("Traceback", out)

    def test_invalid_scan_cache_is_recreated(self):
        write(self.d, ps.CACHE, "{ interrupted")
        rc, out = self.cli("write-profile", stdin=json.dumps(GOOD))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.cli("check")[0], 0)

    def test_confirm_without_a_profile_fails(self):
        rc, out = self.cli("confirm")
        self.assertEqual(rc, 2)
        self.assertIn("not found", out)

    def test_check_missing_fresh_stale(self):
        self.assertTrue(self.cli("check")[1].startswith("MISSING"))
        self.cli("scan")
        self.cli("write-profile", stdin=json.dumps(GOOD))
        self.assertTrue(self.cli("check")[1].startswith("FRESH"))
        write(self.d, "src/bsw/Com_Cfg.c", "// edit\n")
        self.assertEqual(self.cli("check")[0], 0)
        write(self.d, "Dockerfile", "FROM scratch\n")
        rc, out = self.cli("check")
        self.assertEqual(rc, 1)
        self.assertIn("STALE", out)
        self.assertIn("docker", out)

    def test_cited_file_disappears_even_if_coarse_hash_does_not_change(self):
        write(self.d, "src/a.py", "import django\n")
        write(self.d, "src/b.py", "import django\n")
        payload = variant(evidence=["src/a.py"], version=None)
        self.cli("scan")
        self.assertEqual(self.cli("write-profile", stdin=json.dumps(payload))[0], 0)
        self.assertEqual(self.cli("check")[0], 0)
        initial = ps.scan(self.d)["hash"]
        (self.d / "src/a.py").unlink()
        self.assertEqual(ps.scan(self.d)["hash"], initial)
        state, reasons = ps.check(self.d)
        self.assertEqual(state, "STALE")
        self.assertTrue(any("src/a.py" in r for r in reasons))
        self.assertEqual(self.cli("confirm")[0], 2)
        self.assertIn("status: draft", self.profile())

    def test_changed_evidence_is_stale_but_an_uncited_edit_is_not(self):
        self.cli("scan")
        self.cli("write-profile", stdin=json.dumps(GOOD))
        write(self.d, "src/Std_Types.h", "// ordinary uncited edit\n")
        self.assertEqual(self.cli("check")[0], 0)
        initial = ps.scan(self.d)["hash"]
        path = self.d / "README.md"
        path.write_text(path.read_text().replace("Developed according to", "Claims"))
        self.assertEqual(ps.scan(self.d)["hash"], initial)
        self.assertIn("cited evidence changed", self.cli("check")[1])

    def test_vendored_scan_mode_round_trips(self):
        rel = "third_party/tool/config.json"
        write(self.d, rel, '{"django": true}\n')
        p = variant(evidence=[rel], version=None)
        self.cli("scan", "--include-vendored")
        self.assertEqual(self.cli("write-profile", stdin=json.dumps(p))[0], 0)
        self.assertIn("include_vendored: true", self.profile())
        self.assertEqual(self.cli("check")[0], 0)
        self.assertEqual(self.cli("confirm")[0], 0)
        self.assertEqual(self.cli("check")[0], 0)

    def test_oversize_draft_does_not_overwrite_prior_profile(self):
        self.cli("scan")
        self.cli("write-profile", stdin=json.dumps(GOOD))
        before = self.profile()
        p = json.loads(json.dumps(GOOD))
        p["findings"] = [
            {
                "name": f"finding {i}",
                "category": "other",
                "status": "claimed",
                "evidence": ["README.md:2"] * 6,
                "implications": ["check"] * 4,
            }
            for i in range(25)
        ]
        self.assertEqual(self.cli("write-profile", stdin=json.dumps(p))[0], 2)
        self.assertEqual(self.profile(), before)

    def test_catalog_validation_command_and_local_extension_errors(self):
        self.assertEqual(self.cli("validate-catalog")[0], 0)
        write(
            self.d,
            ps.LOCAL_CATALOG,
            json.dumps(
                {
                    "signatures": [
                        {
                            "id": "bad",
                            "name": "B",
                            "category": "other",
                            "anchors": ["b"],
                            "content": ["("],
                            "sample": {"text": "b"},
                        }
                    ]
                }
            ),
        )
        rc, out = self.cli("validate-catalog")
        self.assertEqual(rc, 1)
        self.assertIn("bad regex", out)


class ProfileLintTests(unittest.TestCase):
    def repo(self, profile_text=None, local=None):
        d = Path(tempfile.mkdtemp())
        make_repo(d, {"a": agent()})
        (d / ".github/harness/catalog").mkdir(parents=True)
        (d / ".github/harness/catalog/signatures.json").write_text(
            (REPO / ".github/harness/catalog/signatures.json").read_text()
        )
        if profile_text is not None:
            write(d, ps.PROFILE, profile_text)
        if local is not None:
            write(d, ps.LOCAL_CATALOG, local)
        return d

    def errs(self, d):
        return [e for e in harness_lint.lint(d)[0] if "profile" in e or "catalog" in e]

    def test_valid_and_invalid_profiles(self):
        ok = "---\nstatus: draft\ngenerated: 2026-12-13\nscan_hash: abc\n---\n# P\n"
        self.assertEqual(self.errs(self.repo(ok)), [])
        self.assertTrue(
            any(
                "'status' must be" in e
                for e in self.errs(self.repo(ok.replace("draft", "maybe")))
            )
        )
        self.assertTrue(
            any(
                "missing 'scan_hash'" in e
                for e in self.errs(self.repo(ok.replace("scan_hash: abc\n", "")))
            )
        )
        conf = ok.replace("draft", "confirmed")
        self.assertTrue(
            any("no 'confirmed' date" in e for e in self.errs(self.repo(conf)))
        )
        self.assertEqual(
            self.errs(
                self.repo(conf.replace("---\n#", "confirmed: 2026-12-14\n---\n#"))
            ),
            [],
        )

    def test_profile_size_cap_boundary(self):
        head = "---\nstatus: draft\ngenerated: d\nscan_hash: abc\n---\n"
        self.assertEqual(self.errs(self.repo(head + "x\n" * 145)), [])
        self.assertTrue(
            any("151 lines" in e for e in self.errs(self.repo(head + "x\n" * 146)))
        )

    def test_invalid_local_signature_extension_is_a_lint_error(self):
        bad = json.dumps(
            {
                "signatures": [
                    {
                        "id": "z",
                        "name": "Z",
                        "category": "other",
                        "anchors": ["z"],
                        "content": ["("],
                        "sample": {"text": "z"},
                    }
                ]
            }
        )
        self.assertTrue(
            any(
                e.startswith("catalog:") and "bad regex" in e
                for e in self.errs(self.repo(local=bad))
            )
        )
        self.assertEqual(self.errs(self.repo(local=json.dumps({"signatures": []}))), [])


class DiscovererAgentTests(unittest.TestCase):
    def lint_one(self, extra):
        d = Path(tempfile.mkdtemp())
        text = f"---\ndescription: x. Use when a. Not for b.\ntools: ['read']\n{extra}---\nb\n"
        make_repo(d, {"standards-discoverer": text})
        return harness_lint.lint(d)[0]

    def test_discoverer_is_user_runnable_and_subagent_callable(self):
        self.assertEqual(self.lint_one(""), [])
        self.assertTrue(
            any("picker" in e for e in self.lint_one("user-invocable: false\n"))
        )
        self.assertTrue(
            any(
                "stay invocable" in e
                for e in self.lint_one("disable-model-invocation: true\n")
            )
        )

    def test_discoverer_has_no_edit_tool_and_writes_only_through_scripts(self):
        t = (REPO / ".github/agents/standards-discoverer.agent.md").read_text()
        self.assertNotIn("'edit'", t.split("\n---\n")[0])
        for needle in (
            "profile_scan.py write-profile",
            "profile_scan.py confirm",
            "--include-vendored",
            "05-profile.json",
            "verbatim",
            "claimed",
            "REFERENCES",
        ):
            self.assertIn(needle, t, needle)

    def test_agents_that_need_the_profile_read_it(self):
        for name in ("strategizer", "planner", "coder", "reviewer", "critic", "ask"):
            t = (REPO / ".github/agents" / f"{name}.agent.md").read_text()
            self.assertIn("docs/rules/project-profile.md", t, name)


if __name__ == "__main__":
    unittest.main()
