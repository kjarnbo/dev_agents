#!/usr/bin/env python3
"""Evidence-based project discovery. Stdlib only.

Works out WHAT KIND of project this is from evidence in the repo, for any codebase: languages, layout,
naming and structure conventions, the most-depended-on files, and signals for frameworks, coding,
safety and security standards, platforms and tools. Signals come from a data catalog
(.github/harness/catalog/signatures.json, extended per project by .github/harness/signatures.local.json),
plus a generic detector for standards-like references (ISO/IEC/IEEE/... numbers) the catalog does not know.

  scan [--json] [--include-vendored]   scan, print a bounded summary, cache full JSON in .github/cache/
  check                                is docs/rules/project-profile.md still consistent with the repo?
  write-profile < json                 validate a profile (evidence must exist) and write it as a DRAFT
  confirm                              mark the profile confirmed (the user has reviewed it)
  validate-catalog                     check the catalog and local extension (regexes, samples, negatives)

Versions are reported VERBATIM from files; nothing is mapped from memory. The scan never reads the
harness itself, plan folders or the profile, so they cannot create evidence.
Exit: 0 ok, 1 stale/missing/invalid catalog, 2 invalid input.
"""

import argparse
import datetime
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fm

HERE = Path(__file__).resolve().parent
CATALOG = HERE.parent / "catalog" / "signatures.json"
LOCAL_CATALOG = ".github/harness/signatures.local.json"
CACHE = ".github/cache/profile-scan.json"
PROFILE = "docs/rules/project-profile.md"

IGNORED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    "dist",
    "build",
    "out",
    "target",
    "obj",
    ".idea",
    ".gradle",
    ".next",
    "cmake-build-debug",
    "cmake-build-release",
}
IGNORED_PREFIXES = (
    ".github/harness/",
    ".github/agents/",
    ".github/hooks/",
    ".github/cache/",
    "docs/exec-plans/",
    PROFILE,
)
VENDORED_DIRS = {
    "third_party",
    "thirdparty",
    "3rdparty",
    "vendor",
    "vendors",
    "external",
    "extern",
    "deps",
    "submodules",
    "contrib",
}
GENERATED_DIRS = {
    "generated",
    "gen",
    "autogen",
    "auto_generated",
    "genfiles",
    "gen_src",
}
LANG = {
    ".c": "C",
    ".h": "C/C++ header",
    ".cc": "C++",
    ".cpp": "C++",
    ".cxx": "C++",
    ".hpp": "C++",
    ".hh": "C++",
    ".py": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".java": "Java",
    ".kt": "Kotlin",
    ".go": "Go",
    ".rs": "Rust",
    ".cs": "C#",
    ".rb": "Ruby",
    ".php": "PHP",
    ".swift": "Swift",
    ".m": "Objective-C",
    ".mm": "Objective-C++",
    ".s": "Assembly",
    ".asm": "Assembly",
    ".vhd": "HDL",
    ".v": "HDL",
    ".sv": "HDL",
    ".sh": "Shell",
    ".lua": "Lua",
    ".scala": "Scala",
    ".dart": "Dart",
    ".ino": "Arduino",
}
DOC_EXT = {".md", ".rst", ".txt", ".adoc", ".html", ".htm", ".tex"}
CONFIG_EXT = {
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".cmake",
    ".mk",
    ".arxml",
    ".xml",
    ".conf",
    ".properties",
    ".gradle",
    ".bb",
    ".bbappend",
    ".tf",
    ".lnt",
    ".psprj",
    ".in",
    ".csproj",
}
CONFIG_NAMES = {
    "makefile",
    "gnumakefile",
    "cmakelists.txt",
    "dockerfile",
    "jenkinsfile",
    "gemfile",
    "workspace",
    "build.bazel",
    "module.bazel",
    ".clang-tidy",
    ".clang-format",
    ".editorconfig",
    ".flake8",
    ".gitlab-ci.yml",
    "kconfig",
    "requirements.txt",
}
TEST_DIRS = {
    "test",
    "tests",
    "__tests__",
    "spec",
    "specs",
    "unittest",
    "unittests",
    "ut",
    "testing",
}
TEST_FILE = re.compile(r"^(?:test_.*|.*_test\..*|.*Test\..*|.*\.(?:test|spec)\..*)$")
STD_TOKEN = re.compile(
    r"\b(ISO|IEC|IEEE|ETSI|NIST|RFC|SAE|ASTM|DIN|EN|UL|BS|JIS)(?:/(?:IEC|SAE|IEEE))?"
    r"[ _-]?((?:SP[ _-])?\d{2,6}(?:[-:]\d{1,4})*)\b"
)
YEAR_PREFIXES = {"EN", "BS", "UL", "DIN", "JIS"}
INCLUDE_RX = re.compile(r'^\s*#\s*include\s*"([^"]+)"', re.MULTILINE)
PY_IMPORT_RX = re.compile(
    r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", re.MULTILINE
)
JS_IMPORT_RX = re.compile(r"""(?:from\s+|require\(\s*)['"](\.[^'"]+)['"]""")
FAMILIES = {
    ".c": "c",
    ".h": "c",
    ".cc": "c",
    ".cpp": "c",
    ".cxx": "c",
    ".hpp": "c",
    ".hh": "c",
    ".py": "py",
    ".js": "js",
    ".jsx": "js",
    ".ts": "js",
    ".tsx": "js",
    ".mjs": "js",
}

MAX_CONTENT_FILES = 20000
MAX_READ = 256 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
TIME_BUDGET = 25.0
MAX_SAMPLES = 5
MAX_SUMMARY_SIGNALS = 20
CATEGORIES = {
    "coding-standard",
    "safety-standard",
    "security-standard",
    "process-standard",
    "framework",
    "platform",
    "infrastructure",
    "build-system",
    "language-standard",
    "analysis-tool",
    "formatting",
    "test-framework",
    "domain",
    "architecture",
    "other",
}
STATUSES = {"confirmed", "claimed", "inferred", "unknown"}
MAX_FINDINGS, MAX_EVIDENCE, MAX_IMPLIES, MAX_STRUCT = 25, 6, 4, 12
MAX_PROFILE_LINES = 150


# ------------------------------------------------------------------ catalog
def load_catalog(root=None):
    sigs = {}
    paths = [CATALOG] + ([Path(root) / LOCAL_CATALOG] if root else [])
    for f in paths:
        if f.exists():
            for s in json.loads(f.read_text()).get("signatures", []):
                sigs[s.get("id", f"?{len(sigs)}")] = s
    return list(sigs.values())


def _glob(pat, rel, base):
    pat = pat.lower()
    return fnmatch.fnmatchcase(rel if "/" in pat else base, pat)


def validate_catalog(sigs):
    problems, seen = [], set()
    for s in sigs:
        sid = s.get("id") or "?"
        for k in ("id", "name", "category"):
            if not s.get(k):
                problems.append(f"{sid}: missing '{k}'")
        if sid in seen:
            problems.append(f"{sid}: duplicate id")
        seen.add(sid)
        rxs = []
        for field in ("content", "versions"):
            for rx in s.get(field, []):
                try:
                    rxs.append((field, re.compile(rx, re.IGNORECASE)))
                except re.error as e:
                    problems.append(f"{sid}: bad regex {rx!r}: {e}")
        anchors = [a.lower() for a in s.get("anchors", [])]
        if (s.get("content") or s.get("versions")) and not anchors:
            problems.append(
                f"{sid}: regexes need 'anchors' (a cheap literal prefilter)"
            )
        if not (s.get("files") or s.get("content")):
            problems.append(f"{sid}: needs 'files' or 'content'")
        sample = s.get("sample") or {}
        if not sample:
            problems.append(
                f"{sid}: needs a 'sample' (text and/or file) that must match"
            )
        if "text" in sample:
            low = sample["text"].lower()
            if not any(a in low for a in anchors):
                problems.append(f"{sid}: sample text contains none of its anchors")
            elif not any(rx.search(sample["text"]) for _, rx in rxs):
                problems.append(f"{sid}: sample text matches none of its regexes")
        if "file" in sample:
            name = sample["file"].lower()
            if not any(_glob(p, name, name) for p in s.get("files", [])):
                problems.append(f"{sid}: sample file matches none of its file globs")
        for neg in s.get("negatives", []):
            if any(rx.search(neg) for f, rx in rxs if f == "content"):
                problems.append(f"{sid}: negative sample wrongly matches: {neg!r}")
    return problems


# ------------------------------------------------------------------ file classification
def kind_of(rel):
    p = PurePosixPath(rel)
    name, ext = p.name.lower(), p.suffix.lower()
    if (
        name in CONFIG_NAMES
        or name.startswith(".gitlab-ci")
        or rel.startswith(".github/workflows/")
    ):
        return (
            "config"  # by name first: CMakeLists.txt and requirements.txt are not prose
        )
    if ext in DOC_EXT or any(x.lower() in ("docs", "doc") for x in p.parts[:-1]):
        return "doc"
    if ext in CONFIG_EXT:
        return "config"
    return "source" if ext in LANG else "other"


def _repo_file(root, rel):
    """Only existing regular files reached without symlinks or path traversal."""
    root = Path(root).resolve()
    rel = PurePosixPath(rel)
    if rel.is_absolute() or ".." in rel.parts:
        return None
    path = root / rel
    try:
        if root in path.parents and path.is_file() and path.resolve() == path:
            return path
    except (OSError, RuntimeError):
        pass
    return None


def _git_paths(root):
    """Return Git-visible paths, or None outside a working tree."""
    try:
        r = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard", "-z"],
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
        )
        if r.returncode == 0:
            return {x for x in r.stdout.split("\0") if x}
    except OSError:
        pass
    return None


def list_files(root):
    root = Path(root).resolve()
    listed = _git_paths(root)
    if listed is not None:
        return sorted(x for x in listed if _repo_file(root, x))
    out = []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in IGNORED_DIRS]
        out += [(Path(dp) / f).relative_to(root).as_posix() for f in fns]
    return sorted(f for f in out if _repo_file(root, f))


def classify(rel):
    parts = [x.lower() for x in rel.split("/")]
    if rel.startswith(IGNORED_PREFIXES) or any(x in IGNORED_DIRS for x in parts[:-1]):
        return "ignored"
    if any(x in VENDORED_DIRS for x in parts[:-1]):
        return "vendored"
    if any(x in GENERATED_DIRS for x in parts[:-1]):
        return "generated"
    return "normal"


def _read(path):
    try:
        with open(path, "rb") as fh:
            data = fh.read(MAX_READ)
    except OSError:
        return None
    return None if b"\0" in data[:4096] else data.decode("utf-8", "replace")


def _style(stem):
    if re.fullmatch(r"[a-z][a-z0-9]*", stem):
        return "lowercase"
    if re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)+", stem):
        return "snake_case"
    if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)+", stem):
        return "kebab-case"
    if re.fullmatch(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*", stem):
        return "UPPER_CASE"
    if re.fullmatch(r"[A-Z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+", stem):
        return "Upper_Snake"
    if re.fullmatch(r"[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+|[A-Z][a-z0-9]+", stem):
        return "PascalCase"
    if re.fullmatch(r"[a-z][a-z0-9]*(?:[A-Z][a-z0-9]*)+", stem):
        return "camelCase"
    return "other"


# ------------------------------------------------------------------ scan
def scan(
    root, include_vendored=False, max_files=MAX_CONTENT_FILES, time_budget=TIME_BUDGET
):
    root = Path(root).resolve()
    sigs = load_catalog(root)
    known_numbers = {
        a for s in sigs for a in s.get("anchors", []) if a.isdigit() and len(a) >= 4
    }
    compiled = {
        s["id"]: {
            "content": [re.compile(x, re.IGNORECASE) for x in s.get("content", [])],
            "versions": [re.compile(x, re.IGNORECASE) for x in s.get("versions", [])],
            "anchors": [a.lower() for a in s.get("anchors", [])],
        }
        for s in sigs
    }
    anchor_to_sigs = defaultdict(set)
    for sid, c in compiled.items():
        for a in c["anchors"]:
            anchor_to_sigs[a].add(sid)
    anchor_list = sorted(
        anchor_to_sigs
    )  # plain substring tests on lowercased text beat a regex alternation ~10x
    exact, by_ext, wild = defaultdict(set), defaultdict(set), []
    for s in sigs:
        for pat in s.get("files", []):
            p = pat.lower()
            if not re.search(r"[*?\[]", p):
                exact[p].add(s["id"])
            elif re.fullmatch(r"\*\.[a-z0-9]+", p):
                by_ext[p[1:]].add(s["id"])
            else:
                wild.append((p, s["id"]))

    files = list_files(root)
    counts = Counter(classify(f) for f in files)
    vendored_dirs = Counter()
    ev = {s["id"]: {"kinds": Counter(), "samples": [], "versions": {}} for s in sigs}
    refs = {}
    normal_code, stems, hubs_raw, tests_n = [], set(), Counter(), 0
    scanned, total_bytes, truncated = 0, 0, False
    t0 = time.monotonic()
    text_kinds = {"config", "doc", "source"}

    def add_sample(sid, kind, rel, line, text):
        item = (kind, f"{rel}:{line}: {text.strip()[:110]}")
        if item not in ev[sid]["samples"]:
            ev[sid]["samples"].append(item)

    for rel in files:
        cls = classify(rel)
        if cls == "ignored":
            continue
        if cls == "vendored":
            vendored_dirs[
                next(x for x in rel.split("/") if x.lower() in VENDORED_DIRS)
            ] += 1
            if not include_vendored:
                continue
        base = PurePosixPath(rel).name.lower()
        ext = PurePosixPath(rel).suffix.lower()
        hit = set(exact.get(base, ())) | set(by_ext.get(ext, ()))
        hit |= {sid for pat, sid in wild if _glob(pat, rel.lower(), base)}
        for sid in hit:
            ev[sid]["kinds"]["artifact"] += 1
            if len(ev[sid]["samples"]) < 40:
                ev[sid]["samples"].append(("artifact", rel))
        kind = kind_of(rel)
        if cls in ("normal",) and ext in LANG:
            normal_code.append(rel)
            stems.add(PurePosixPath(rel).stem.lower())
            if TEST_FILE.match(PurePosixPath(rel).name):
                tests_n += 1
        if kind not in text_kinds:
            continue
        if (
            scanned >= max_files
            or total_bytes >= MAX_TOTAL_BYTES
            or time.monotonic() - t0 > time_budget
        ):
            truncated = True
            continue
        text = _read(root / rel)
        if text is None:
            continue
        scanned += 1
        total_bytes += len(text)
        low = text.lower()
        hits = [a for a in anchor_list if a in low]
        for sid in {s for a in hits for s in anchor_to_sigs.get(a, ())}:
            c, found = compiled[sid], False
            for rx in c["content"]:
                ms = list(rx.finditer(text))[:200]
                if ms:
                    found = True
                    ev[sid]["kinds"][kind] += len(ms)
                    for m in ms[:2]:
                        line = text.count("\n", 0, m.start()) + 1
                        add_sample(sid, kind, rel, line, text.splitlines()[line - 1])
            for rx in c["versions"]:
                for m in list(rx.finditer(text))[:20]:
                    val = (m.group(1) if m.lastindex else m.group(0)).strip()[:80]
                    line = text.count("\n", 0, m.start()) + 1
                    slot = ev[sid]["versions"].setdefault(
                        val, {"count": 0, "at": f"{rel}:{line}"}
                    )
                    slot["count"] += 1
                    found = True
            if found and not ev[sid]["kinds"][kind] and kind:
                ev[sid]["kinds"][kind] += 0
        if any(
            p in text
            for p in (
                "ISO",
                "IEC",
                "IEEE",
                "ETSI",
                "NIST",
                "RFC",
                "SAE",
                "ASTM",
                "DIN",
                "EN ",
                "UL ",
                "BS ",
                "JIS",
            )
        ):
            for m in list(STD_TOKEN.finditer(text))[:100]:
                pre, num = m.group(1), m.group(2)
                digits = re.sub(r"\D.*", "", num)
                if pre in YEAR_PREFIXES and re.fullmatch(r"(?:19|20)\d\d", digits):
                    continue
                if any(digits.startswith(k) for k in known_numbers):
                    continue
                tok = f"{pre} {num}".upper()
                line = text.count("\n", 0, m.start()) + 1
                slot = refs.setdefault(
                    tok, {"count": 0, "at": f"{rel}:{line}", "kinds": Counter()}
                )
                slot["count"] += 1
                slot["kinds"][kind] += 1
        if cls == "normal" and FAMILIES.get(ext):
            fam = FAMILIES[ext]
            rx = {"c": INCLUDE_RX, "py": PY_IMPORT_RX, "js": JS_IMPORT_RX}[fam]
            for m in rx.finditer(text):
                tgt = next((g for g in m.groups() if g), "")
                hubs_raw[
                    (
                        fam,
                        PurePosixPath(
                            tgt.replace(".", "/") if fam == "py" else tgt
                        ).name,
                    )
                ] += 1

    # ---- signals
    signals = []
    for s in sigs:
        k = ev[s["id"]]["kinds"]
        if not (sum(k.values()) or ev[s["id"]]["versions"]):
            continue
        strong = bool(k["artifact"] or k["config"])
        order = {"artifact": 0, "config": 1, "source": 2, "doc": 3, "other": 4}
        samples = [
            t
            for _, t in sorted(ev[s["id"]]["samples"], key=lambda x: order.get(x[0], 9))
        ][:MAX_SAMPLES]
        versions = sorted(
            ({"value": v, **d} for v, d in ev[s["id"]]["versions"].items()),
            key=lambda x: (-x["count"], x["value"]),
        )[:6]
        signals.append(
            {
                "id": s["id"],
                "name": s["name"],
                "category": s["category"],
                "strength": "strong" if strong else "weak",
                "evidence": {a: n for a, n in k.items() if n},
                "versions": versions,
                "samples": samples,
            }
        )
    signals.sort(key=lambda x: (x["strength"] != "strong", x["category"], x["id"]))

    # ---- structure
    code = [f for f in normal_code]
    lang_count = Counter(LANG[PurePosixPath(f).suffix.lower()] for f in code)
    total_code = sum(lang_count.values()) or 1
    languages = [
        {"name": n, "files": c, "share": round(c / total_code, 3)}
        for n, c in lang_count.most_common(6)
    ]
    normal_all = [f for f in files if classify(f) == "normal"]
    top = defaultdict(lambda: {"files": 0, "exts": Counter()})
    child = defaultdict(Counter)
    for f in normal_all:
        parts = f.split("/")
        key = parts[0] if len(parts) > 1 else "."
        top[key]["files"] += 1
        top[key]["exts"][PurePosixPath(f).suffix.lower() or "(none)"] += 1
        if len(parts) > 2:
            child[parts[0]][parts[1]] += 1
    top_list = [
        {"path": k, "files": v["files"], "exts": dict(v["exts"].most_common(3))}
        for k, v in sorted(top.items(), key=lambda kv: (-kv[1]["files"], kv[0]))[:15]
    ]
    children = {
        d: [{"path": f"{d}/{n}", "files": c} for n, c in child[d].most_common(8)]
        for d in [t["path"] for t in top_list[:6]]
        if d in child
    }
    stems_list = [PurePosixPath(f).stem for f in code]
    styles = Counter(_style(s) for s in stems_list)
    prefixes = Counter(
        s.split("_", 1)[0]
        for s in stems_list
        if "_" in s and 2 <= len(s.split("_", 1)[0]) <= 12
    )
    heads = {
        PurePosixPath(f).stem.lower()
        for f in code
        if PurePosixPath(f).suffix.lower() in (".h", ".hpp", ".hh")
    }
    impls = [
        PurePosixPath(f).stem.lower()
        for f in code
        if PurePosixPath(f).suffix.lower() in (".c", ".cpp", ".cc", ".cxx")
    ]
    test_dirs = sorted(
        {p for f in normal_all for p in f.split("/")[:-1] if p.lower() in TEST_DIRS}
    )[:6]
    names_lower = {PurePosixPath(f).name.lower() for f in normal_all}
    hubs = [
        {"name": n, "family": fam, "count": c}
        for (fam, n), c in sorted(hubs_raw.items(), key=lambda kv: (-kv[1], kv[0][1]))
        if (PurePosixPath(n).stem.lower() in stems or n.lower() in names_lower)
        and c >= 2
    ][:8]
    tooling = sorted(
        f
        for f in files
        if classify(f) == "normal"
        and f.count("/") <= 2
        and (
            PurePosixPath(f).name.lower() in CONFIG_NAMES
            or f.startswith(".github/workflows/")
            or PurePosixPath(f).suffix.lower() in {".toml", ".cmake", ".gradle", ".tf"}
        )
    )[:40]
    ref_list = sorted(
        (
            {"token": t, "count": d["count"], "at": d["at"], "kinds": dict(d["kinds"])}
            for t, d in refs.items()
        ),
        key=lambda x: (-x["count"], x["token"]),
    )[:15]
    facts = {
        "signals": sorted((s["id"], s["strength"]) for s in signals),
        "versions": sorted({v["value"] for s in signals for v in s["versions"]}),
        "languages": sorted(x["name"] for x in languages if x["share"] >= 0.05),
        "top": sorted(t["path"] for t in top_list),
        "hubs": [h["name"] for h in hubs[:5]],
        "refs": sorted(r["token"] for r in ref_list[:10]),
    }
    return {
        "version": 1,
        "coverage": {
            "files_total": len(files),
            "files_scanned": scanned,
            "truncated": truncated,
            "classes": dict(counts),
            "vendored_dirs": dict(vendored_dirs.most_common(8)),
            "include_vendored": include_vendored,
        },
        "languages": languages,
        "layout": {"top": top_list, "children": children},
        "naming": {
            "file_styles": {
                k: round(v / max(len(stems_list), 1), 2)
                for k, v in styles.most_common(4)
            },
            "prefixes": [[p, n] for p, n in prefixes.most_common(8) if n >= 3],
            "header_impl_pairing": (
                round(sum(1 for i in impls if i in heads) / len(impls), 2)
                if impls
                else None
            ),
            "test_dirs": test_dirs,
            "test_files": tests_n,
        },
        "hubs": hubs,
        "signals": signals,
        "references": ref_list,
        "tooling": tooling,
        "facts": facts,
        "hash": hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()[
            :16
        ],
    }


def summarize(r):
    cov = r["coverage"]
    out = [
        f"SCAN hash={r['hash']} files={cov['files_total']} scanned={cov['files_scanned']}"
        + (" TRUNCATED(budget)" if cov["truncated"] else "")
    ]
    if cov["vendored_dirs"] and not cov["include_vendored"]:
        out.append(
            "vendored (excluded from signals; rerun with --include-vendored if evidence lives there): "
            + ", ".join(f"{d}({n})" for d, n in cov["vendored_dirs"].items())
        )
    out.append(
        "LANGUAGES: "
        + ", ".join(f"{x['name']} {int(x['share'] * 100)}%" for x in r["languages"])
    )
    out.append(
        "LAYOUT: "
        + "; ".join(
            f"{t['path']}/ {t['files']}f {','.join(t['exts'])}"
            for t in r["layout"]["top"][:10]
        )
    )
    n = r["naming"]
    out.append(
        "NAMING: files "
        + ", ".join(f"{k} {int(v * 100)}%" for k, v in n["file_styles"].items())
        + (
            "; prefixes " + ", ".join(f"{p}_({c})" for p, c in n["prefixes"][:6])
            if n["prefixes"]
            else ""
        )
        + (
            f"; header/impl pairing {int(n['header_impl_pairing'] * 100)}%"
            if n["header_impl_pairing"] is not None
            else ""
        )
        + f"; test files {n['test_files']}"
        + (f"; test dirs {','.join(n['test_dirs'])}" if n["test_dirs"] else "")
    )
    if r["hubs"]:
        out.append(
            "MOST-DEPENDED-ON: "
            + ", ".join(f"{h['name']}({h['count']})" for h in r["hubs"])
        )
    out.append(
        "SIGNALS (strong = file or config evidence; weak = only docs/comments mention it):"
    )
    for s in r["signals"][:MAX_SUMMARY_SIGNALS]:
        ev = ",".join(f"{k}:{v}" for k, v in s["evidence"].items())
        ver = (
            (
                "; versions: "
                + ", ".join(f"{v['value']}x{v['count']}" for v in s["versions"][:3])
            )
            if s["versions"]
            else ""
        )
        out.append(f"  [{s['strength']}] {s['id']} ({s['category']}) {ev}{ver}")
        out += [f"      {x}" for x in s["samples"][:2]]
    extra = len(r["signals"]) - MAX_SUMMARY_SIGNALS
    if extra > 0:
        out.append(
            f"  ... {extra} more signals in {CACHE}; inspect relevant entries only."
        )
    if not r["signals"]:
        out.append("  (none matched the catalog)")
    if r["references"]:
        out.append(
            "STANDARD-LIKE REFERENCES not in the catalog (interpret them yourself):"
        )
        out += [
            f"  {x['token']} x{x['count']} first at {x['at']}"
            for x in r["references"][:10]
        ]
    if r["tooling"]:
        out.append("TOOLING FILES: " + ", ".join(r["tooling"][:20]))
    return "\n".join(out)


# ------------------------------------------------------------------ profile
def _profile_path(root):
    return Path(root) / PROFILE


def _evidence_ok(root, ev, include_vendored=False, listed=None):
    """Return (kind, cited text, error). Evidence is path, path:line or user: words."""
    if not isinstance(ev, str) or not ev.strip() or "\n" in ev or "\r" in ev:
        return None, "", "evidence must be a non-empty single-line string"
    if ev.startswith("user:"):
        if not ev.removeprefix("user:").strip():
            return None, "", "user evidence has no statement"
        return "user", ev, None
    m = re.fullmatch(r"(.+?)(?::(\d+))?", ev.strip())
    rel = m.group(1).removeprefix("./")
    f = _repo_file(root, rel)
    if f is None:
        return None, "", f"evidence '{ev}' does not exist in the repo as a regular file"
    rel = PurePosixPath(rel).as_posix()
    cls = classify(rel)
    if (
        cls == "ignored"
        or (cls == "vendored" and not include_vendored)
        or (listed is not None and rel not in listed)
    ):
        return None, "", f"evidence '{ev}' is excluded from discovery"
    # Bound reads just as the scanner does. A version at a cited line must
    # actually occur on that line, not merely somewhere else in the file.
    try:
        with f.open(encoding="utf-8", errors="replace") as fh:
            text = fh.read(1_000_000)
    except OSError as exc:
        return None, "", f"cannot read evidence '{ev}': {exc}"
    if m.group(2):
        line = int(m.group(2))
        lines = text.splitlines()
        if line < 1:
            return None, "", f"evidence '{ev}': line numbers start at 1"
        if line > len(lines):
            return None, "", f"evidence '{ev}': file has fewer than {line} lines"
        text = lines[line - 1]
    return kind_of(rel), text, None


def _evidence_hash(root, evidence, include_vendored=False):
    """Fingerprint the cited content, not the whole source tree."""
    values, errors = [], []
    listed = _git_paths(root)
    for ev in evidence:
        kind, text, error = _evidence_ok(root, ev, include_vendored, listed)
        if error:
            errors.append(error)
        else:
            values.append((ev, kind, hashlib.sha256(text.encode("utf-8")).hexdigest()))
    digest = hashlib.sha256(
        json.dumps(sorted(values), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return digest, errors


def validate_profile(root, p, include_vendored=False):
    errs = []
    if not isinstance(p, dict):
        return ["profile must be a JSON object"]
    listed = _git_paths(root)
    if not isinstance(p.get("summary"), str) or not p["summary"].strip():
        errs.append("'summary' (one line) is required")
    findings = p.get("findings")
    if not isinstance(findings, list) or not findings:
        return errs + ["'findings' must be a non-empty list"]
    if len(findings) > MAX_FINDINGS:
        errs.append(
            f"too many findings ({len(findings)} > {MAX_FINDINGS}); merge or drop the least useful"
        )
    for i, f in enumerate(findings, 1):
        if not isinstance(f, dict):
            errs.append(f"finding {i}: must be an object")
            continue
        tag = f"finding {i} ({f.get('name', '?')})"
        for k in ("name", "category", "status"):
            if not f.get(k):
                errs.append(f"{tag}: missing '{k}'")
        if f.get("category") not in CATEGORIES:
            errs.append(f"{tag}: category must be one of {sorted(CATEGORIES)}")
        status = f.get("status")
        if status not in STATUSES:
            errs.append(f"{tag}: status must be one of {sorted(STATUSES)}")
            continue
        evs = f.get("evidence") or []
        if not isinstance(evs, list):
            errs.append(f"{tag}: evidence must be a list")
            continue
        if len(evs) > MAX_EVIDENCE:
            errs.append(f"{tag}: at most {MAX_EVIDENCE} evidence entries")
        if len(f.get("implications") or []) > MAX_IMPLIES or any(
            len(x) > 160 for x in f.get("implications") or []
        ):
            errs.append(f"{tag}: at most {MAX_IMPLIES} implications of 160 chars")
        kinds, texts = [], []
        for ev in evs:
            kind, text, err = _evidence_ok(root, ev, include_vendored, listed)
            if err:
                errs.append(f"{tag}: {err}")
            else:
                kinds.append(kind)
                texts.append(text if kind != "user" else ev)
        if status == "confirmed" and not (
            set(kinds) & {"config", "source", "other", "user"}
        ):
            errs.append(
                f"{tag}: 'confirmed' needs evidence from config, source or the user, not documents alone. Use 'claimed'."
            )
        if status == "claimed" and not kinds:
            errs.append(f"{tag}: 'claimed' needs at least one evidence entry")
        if status == "inferred" and not str(f.get("basis", "")).strip():
            errs.append(f"{tag}: 'inferred' needs a 'basis'")
        ver = f.get("version")
        if ver is not None and not isinstance(ver, str):
            errs.append(f"{tag}: version must be a verbatim string")
            continue
        if (
            ver
            and status in ("confirmed", "claimed")
            and not any(ver in t for t in texts)
        ):
            errs.append(
                f"{tag}: version '{ver}' does not appear in the cited evidence. Copy it verbatim, or put a mapping in 'version_note'."
            )
    st = p.get("structure") or {}
    for k in ("layout", "naming"):
        if len(st.get(k) or []) > MAX_STRUCT:
            errs.append(f"structure.{k}: at most {MAX_STRUCT} entries")
    return errs


def render_profile(p, scan_hash, evidence_hash, include_vendored):
    today = datetime.date.today().isoformat()
    L = [
        "---",
        "status: draft",
        f"generated: {today}",
        f"scan_hash: {scan_hash}",
        f"evidence_hash: {evidence_hash}",
        f"include_vendored: {'true' if include_vendored else 'false'}",
        "---",
        "# Project profile",
        "",
        f"> {p['summary'].strip()}",
        "",
        "Discovered from evidence in the repo. `confirmed` = config/source evidence read; `claimed` = only documents",
        "or comments say so; `inferred` = reasoning; `unknown` = looked for, not found. Edit freely; re-run the",
        "standards-discoverer to refresh.",
        "",
        "## Findings",
    ]
    for f in p["findings"]:
        ver = f" — version: `{f['version']}`" if f.get("version") else ""
        L.append(f"- **[{f['status']}] {f['name']}** ({f['category']}){ver}")
        if f.get("version_note"):
            L.append(
                f"  - version note (unverified general knowledge): {f['version_note']}"
            )
        if f.get("evidence"):
            L.extend(f"  - evidence: {ev}" for ev in f["evidence"])
        if f.get("basis"):
            L.append(f"  - basis: {f['basis']}")
        for x in f.get("implications") or []:
            L.append(f"  - implies: {x}")
    st = p.get("structure") or {}
    L += ["", "## Structure"]
    for k, title in (("layout", "Layout"), ("naming", "Naming and conventions")):
        items = st.get(k) or []
        if items:
            L.append(f"**{title}**")
            L += [
                f"- {x['path']} — {x['role']}" if isinstance(x, dict) else f"- {x}"
                for x in items
            ]
    if st.get("tests"):
        L.append(f"**Tests**: {st['tests']}")
    if p.get("questions"):
        L += ["", "## Open questions"] + [f"- [ ] {q}" for q in p["questions"][:5]]
    return "\n".join(L) + "\n"


def _read_scan_cache(root):
    try:
        data = json.loads((Path(root) / CACHE).read_text(encoding="utf-8"))
        if (
            isinstance(data, dict)
            and isinstance(data.get("hash"), str)
            and isinstance(data.get("coverage"), dict)
            and isinstance(data.get("facts"), dict)
        ):
            return data
    except (OSError, ValueError):
        pass
    return {}


def write_profile(root, p, include_vendored=False):
    # The scanner, not an agent-supplied hash, identifies the scan and its mode.
    cached = Path(root) / CACHE
    previous = _read_scan_cache(root)
    include_vendored = include_vendored or previous.get("coverage", {}).get(
        "include_vendored", False
    )
    errs = validate_profile(root, p, include_vendored)
    if errs:
        return None, errs
    snapshot = previous
    if (
        not isinstance(snapshot.get("hash"), str)
        or snapshot.get("coverage", {}).get("include_vendored") != include_vendored
    ):
        snapshot = scan(root, include_vendored)
    evidence = [ev for f in p["findings"] for ev in f.get("evidence") or []]
    evidence_hash, errs = _evidence_hash(root, evidence, include_vendored)
    if errs:
        return None, errs
    rendered = render_profile(p, snapshot["hash"], evidence_hash, include_vendored)
    # Reserve one line for the confirmation date.
    if len(rendered.splitlines()) >= MAX_PROFILE_LINES:
        return None, [
            f"profile exceeds {MAX_PROFILE_LINES - 1} draft lines; trim findings"
        ]
    dest = _profile_path(root)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(rendered, encoding="utf-8")
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_text(json.dumps(snapshot, indent=1), encoding="utf-8")
    return dest, []


def confirm(root):
    f = _profile_path(root)
    if not f.exists():
        return False, f"{PROFILE} not found. Run discovery first."
    state, reasons = check(root)
    if state != "FRESH":
        return False, "profile must be refreshed before confirmation: " + "; ".join(
            reasons
        )
    text = f.read_text(encoding="utf-8")
    new, n = re.subn(
        r"^status:\s*\w+", "status: confirmed", text, count=1, flags=re.MULTILINE
    )
    if not n:
        return False, "profile has no status line"
    if re.search(r"^confirmed:", new, re.MULTILINE):
        new = re.sub(
            r"^confirmed:.*$",
            f"confirmed: {datetime.date.today().isoformat()}",
            new,
            count=1,
            flags=re.MULTILINE,
        )
    else:
        new = new.replace(
            "status: confirmed",
            f"status: confirmed\nconfirmed: {datetime.date.today().isoformat()}",
            1,
        )
    if len(new.splitlines()) > MAX_PROFILE_LINES:
        return False, f"profile exceeds {MAX_PROFILE_LINES} lines"
    f.write_text(new, encoding="utf-8")
    return True, "confirmed"


def check(root):
    f = _profile_path(root)
    if not f.exists():
        return "MISSING", [f"no {PROFILE}; run the standards-discoverer"]
    meta, body = fm.parse(f.read_text(encoding="utf-8"))
    include_vendored = meta.get("include_vendored") == "true"
    evidence = re.findall(r"^  - evidence: (.+)$", body, re.MULTILINE)
    evidence_hash, reasons = _evidence_hash(root, evidence, include_vendored)
    if not meta.get("evidence_hash"):
        reasons.append("profile predates evidence tracking; refresh it once")
    elif meta["evidence_hash"] != evidence_hash:
        reasons.append("cited evidence changed; refresh the affected findings")
    fresh = scan(root, include_vendored)
    if meta.get("scan_hash") == fresh["hash"]:
        return ("STALE", reasons) if reasons else ("FRESH", [])
    reasons.append(f"scan hash changed ({meta.get('scan_hash')} -> {fresh['hash']})")
    cached = Path(root) / CACHE
    if cached.exists():
        old = _read_scan_cache(root).get("facts", {})
        for key in ("signals", "versions", "languages", "top", "hubs", "refs"):
            a, b = {json.dumps(x) for x in old.get(key, [])}, {
                json.dumps(x) for x in fresh["facts"][key]
            }
            reasons += [f"{key}: new {x}" for x in sorted(b - a)[:5]] + [
                f"{key}: gone {x}" for x in sorted(a - b)[:5]
            ]
    return "STALE", reasons


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "cmd", choices=["scan", "check", "write-profile", "confirm", "validate-catalog"]
    )
    p.add_argument("--root", default=".")
    p.add_argument("--json", action="store_true")
    p.add_argument("--include-vendored", action="store_true")
    a = p.parse_args()
    root = Path(a.root).resolve()
    if a.cmd == "validate-catalog":
        problems = validate_catalog(load_catalog(root))
        print("\n".join(problems) or "catalog ok")
        return 1 if problems else 0
    if a.cmd == "scan":
        r = scan(root, a.include_vendored)
        cache = root / CACHE
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(r, indent=1))
        print(json.dumps(r, indent=1) if a.json else summarize(r))
        return 0
    if a.cmd == "check":
        state, reasons = check(root)
        print(state, *reasons, sep="\n  " if reasons else "")
        return 0 if state == "FRESH" else 1
    if a.cmd == "confirm":
        ok, msg = confirm(root)
        print(msg)
        return 0 if ok else 2
    try:
        payload = json.load(sys.stdin)
    except ValueError as e:
        print(f"ERROR invalid JSON: {e}")
        return 2
    dest, errs = write_profile(root, payload, a.include_vendored)
    for e in errs:
        print("ERROR", e)
    if errs:
        print(f"{len(errs)} problem(s); nothing written")
        return 2
    print(f"wrote {dest.relative_to(root).as_posix()} (status: draft)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
