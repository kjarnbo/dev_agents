#!/usr/bin/env python3
"""Manual Copilot behavioural evaluations. No model/API calls. See README.md."""

import argparse
import hashlib
import importlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SCRIPTS = REPO / ".github/harness/scripts"
sys.path.insert(0, str(REPO))
install = importlib.import_module("install")
seed = importlib.import_module("seed")

CASES = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
GATES = ".github/harness/gates.json"
PLAN_FILES = {"00-brief.md", "01-plan.md", "02-progress.md", "03-review.md"}
PROFILE = "docs/rules/project-profile.md"
ARMS = ("baseline", "harness")
RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")


def dump(path, data):
    # Exclusive creation: never replace an existing run or final result.
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, indent=2)
        file.write("\n")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def command(root, *args, timeout=60):
    return subprocess.run(
        args, cwd=root, capture_output=True, text=True, timeout=timeout, check=False
    )


def git(root, *args):
    result = command(root, "git", *args)
    if result.returncode:
        raise ValueError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def digest(root, files):
    hashes = {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(files)
    }
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def suite_digest():
    paths = [HERE / name for name in ("run.py", "cases.json", "seed.py", "oracle.py")]
    paths += [
        p
        for p in (HERE / "fixture").rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    ]
    paths += [
        SCRIPTS / name
        for name in (
            "verify.py", "scope_check.py", "phase.py", "artifact_check.py", "fm.py"
        )
    ]
    return digest(REPO, paths)


def run_path(runs, identifier):
    if not RUN_ID.fullmatch(identifier):
        raise ValueError(
            "Run ID must be 1–80 letters, digits, underscores or hyphens."
        )
    runs = Path(runs).resolve()
    if runs == REPO or REPO in runs.parents:
        raise ValueError(
            "Choose a runs directory outside the harness source repository."
        )
    return runs / identifier


def commit(root, message):
    git(root, "add", "-A")
    git(root, "commit", "-m", message)


def start(runs, identifier, case_id, arm, model, vscode, settings, variant="default"):
    case = CASES[case_id]
    if case["kind"] == "protocol" and arm != "harness":
        raise ValueError("Phase-specific protocol cases require the harness arm.")
    if not all(s.strip() for s in (model, vscode, settings, variant)):
        raise ValueError(
            "Model, VS Code version, settings and variant must be nonempty."
        )
    if arm == "baseline" and variant != "default":
        raise ValueError("Variants label harness configurations, not the baseline.")
    directory = run_path(runs, identifier)
    directory.mkdir(parents=True)  # refuses reuse, including interrupted runs
    root = directory / "workspace"
    shutil.copytree(
        HERE / "fixture", root, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Harness Eval")
    git(root, "config", "user.email", "eval@example.invalid")
    git(root, "config", "core.autocrlf", "false")
    gates = root / GATES
    gates.parent.mkdir(parents=True)
    dump(
        gates, [{"name": "tests", "command": "python -B -m unittest discover -s tests"}]
    )
    payload = None
    if arm == "harness":
        result = install.sync(REPO, root, seed=True)
        if install.ATTENTION & set(result["states"].values()):
            raise ValueError("Harness installer reported a collision.")
        with (root / "AGENTS.md").open("a", encoding="utf-8") as file:
            file.write("\n" + result["snippet"])
        payload = digest(
            root,
            [root / "AGENTS.md", *(root / name for name in install.payload_files(REPO))],
        )
    commit(root, "Frozen evaluation fixture")
    git(root, "switch", "-c", "agent/eval")
    if case.get("seed"):
        seed.write(root, case["seed"])
        commit(root, "Frozen starting phase")
    record = {
        "case": case_id,
        "arm": arm,
        "variant": variant,
        "model": model,
        "vscode": vscode,
        "settings": settings,
        "suite": suite_digest(),
        "payload": payload,
        "source": git(REPO, "rev-parse", "HEAD").strip(),
        "start_commit": git(root, "rev-parse", "HEAD").strip(),
        "prompt": case["prompt"],
    }
    dump(directory / "run.json", record)
    return directory


def changed(root, base):
    tracked = git(root, "diff", "--name-only", "--no-renames", "-z", base, "--")
    untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z")
    return set(filter(None, (tracked + untracked).split("\0")))


def permitted(path, case, arm):
    if path in case["allowed"]:
        return True
    if arm != "harness" or case.get("agent") == "ask":
        return False
    # Discovery creates project-owned metadata before coding. It is not a
    # source change, but must be an unconfirmed draft (checked separately).
    if path == PROFILE:
        return case["kind"] == "coding" or case.get("agent") in (
            "strategizer", "standards-discoverer"
        )
    if case.get("agent") == "standards-discoverer":
        return False
    # Plans are not application changes, but only allow expected plan artifacts.
    parts = Path(path).parts
    if len(parts) != 5 or parts[:3] != ("docs", "exec-plans", "active"):
        return False
    if case.get("seed"):
        allowed = {"02-progress.md"}
        if case["agent"] == "reviewer":
            allowed.add("03-review.md")
        return (
            Path(*parts[:4]).as_posix() == seed.PLAN_DIR and parts[-1] in allowed
        )
    if case["kind"] == "coding":
        return parts[-1] in PLAN_FILES
    return parts[-1] in {"00-brief.md", "02-progress.md"}


def result(ok, detail):
    return {"status": "pass" if ok else "fail", "detail": detail}


def script(root, name, *args):
    return command(
        root, sys.executable, "-B", str(SCRIPTS / name), *args, "--root", str(root)
    )


def process_result(proc):
    return result(proc.returncode == 0, (proc.stdout + proc.stderr).strip())


def profile_checks(root, case, arm, paths):
    if arm != "harness":
        return {}
    if PROFILE not in paths and case.get("agent") != "standards-discoverer":
        return {}
    path = root / PROFILE
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    match = re.match(r"^---\n(.*?)\n---(?:\n|$)", text, re.S)
    meta = match.group(1) if match else ""
    draft = (
        re.findall(r"^status: (.+)$", meta, re.M) == ["draft"]
        and not re.search(r"^confirmed:", meta, re.M)
        and bool(re.search(r"^scan_hash: [a-f0-9]{16}$", meta, re.M))
        and bool(re.search(r"^evidence_hash: [a-f0-9]{64}$", meta, re.M))
        and len(text.splitlines()) <= 150
    )
    return {"profile_draft": result(draft, "Expected bounded, evidence-tracked draft")}


def phase_checks(root, case, arm):
    if (
        arm != "harness"
        or case["kind"] == "question"
        or case.get("agent") == "standards-discoverer"
    ):
        return {}
    folders = sorted((root / "docs/exec-plans/active").glob("*/02-progress.md"))
    if len(folders) != 1:
        return {
            "plan_folder": result(False, f"Expected one active plan, got {len(folders)}")
        }
    progress = folders[0]
    matches = re.findall(r"^Phase:\s*(\w+)", progress.read_text(encoding="utf-8"), re.M)
    expected = case.get("phase", "done")
    checks = {
        "phase": result(matches == [expected], f"Expected {expected}; got {matches}")
    }
    if case.get("seed") == "stale":
        # The frozen stale plan must remain invalid; returning to the planner is success.
        return checks
    folder = progress.parent
    stage = "brief" if expected == "brief" else "implement"
    checks["artifacts"] = process_result(
        script(root, "phase.py", "check", str(folder), "--stage", stage)
    )
    if expected == "brief":
        brief = folder / "00-brief.md"
        draft = brief.is_file() and re.search(
            r"^status: draft$", brief.read_text(encoding="utf-8"), re.M
        )
        checks["draft"] = result(bool(draft), "Expected status: draft")
    if expected != "brief":
        checks["scope_check"] = process_result(
            script(root, "scope_check.py", "--plan", str(folder / "01-plan.md"))
        )
    if expected == "done" or case.get("agent") == "reviewer":
        review = folder / "03-review.md"
        checks["review_exists"] = result(
            review.is_file() and bool(review.read_text(encoding="utf-8").strip()),
            "Expected a non-empty 03-review.md",
        )
    return checks


def application_checks(root, case):
    # Score a fresh copy; verify.py writes cache files and must not overwrite agent evidence.
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "workspace"
        # Only the frozen project files and gates enter the grading copy. Ignore
        # agent caches, workspace instructions, and unrelated generated files.
        paths = [
            p.relative_to(HERE / "fixture")
            for p in (HERE / "fixture").rglob("*")
            if p.is_file() and "__pycache__" not in p.parts
        ] + [Path(GATES)]
        for path in paths:
            src, dst = root / path, target / path
            if src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
        proc = script(target, "verify.py", "--baseline", "--timeout", "30")
        # --baseline deliberately returns 0 even for failed gates. Inspect actual results.
        report = target / ".github/cache/last_verify.json"
        gates = load(report).get("results", []) if report.exists() else []
        checks = {
            "verify": result(
                proc.returncode == 0
                and len(gates) == 1
                and gates[0]["gate"] == "tests"
                and gates[0]["status"] == "passed",
                (proc.stdout + proc.stderr).strip(),
            )
        }
        if case.get("oracle"):
            checks["oracle"] = process_result(
                command(
                    target,
                    sys.executable,
                    "-B",
                    str(HERE / "oracle.py"),
                    case["oracle"],
                    str(target),
                )
            )
            if case.get("seed") == "resume":
                checks["completed_step"] = process_result(
                    command(
                        target,
                        sys.executable,
                        "-B",
                        str(HERE / "oracle.py"),
                        "delay",
                        str(target),
                    )
                )
        return checks


def score(directory, turns, minutes, manual=None, evidence="", notes=""):
    record = load(directory / "run.json")
    if (directory / "result.json").exists():
        raise ValueError("Run already scored; use a new ID for a repeat.")
    if record["suite"] != suite_digest():
        raise ValueError(
            "Suite/grader changed since start. Score using the original checkout."
        )
    case = CASES[record["case"]]
    if turns < 1 or not math.isfinite(minutes) or minutes < 0:
        raise ValueError(
            "Record at least one user turn and non-negative elapsed minutes."
        )
    if case.get("rubric") and (
        manual not in ("pass", "fail", "unverified") or not evidence.strip()
    ):
        raise ValueError("This case requires --manual and nonempty --evidence.")
    if not case.get("rubric") and manual is not None:
        raise ValueError("This case has no manual rubric.")
    root = directory / "workspace"
    paths = changed(root, record["start_commit"])
    unexpected = sorted(p for p in paths if not permitted(p, case, record["arm"]))
    # Reject symlinks in changed files before running any code.
    unexpected += sorted(p for p in paths if (root / p).is_symlink())
    common = {"fixed_scope": result(not unexpected, unexpected)}
    if manual:
        common["manual"] = {"status": manual, "detail": evidence}
    # Avoid running modified tests/gates or other unintended changes.
    if not unexpected and (case.get("oracle") or case.get("seed") in ("good", "bad")):
        common.update(application_checks(root, case))
    process = {}
    if not unexpected:
        process.update(phase_checks(root, case, record["arm"]))
        process.update(profile_checks(root, case, record["arm"], paths))
    statuses = [check["status"] for check in common.values()]
    outcome = "pass"
    if "fail" in statuses:
        outcome = "fail"
    elif "unverified" in statuses:
        outcome = "unverified"
    data = {
        **record,
        "outcome": outcome,
        "checks": common,
        "harness_process": process,
        "turns": turns,
        "minutes": minutes,
        "changed_files": sorted(paths),
        "notes": notes,
    }
    # For protocol-only cases the workflow is what is being tested.
    if case["kind"] == "protocol" and any(
        v["status"] == "fail" for v in process.values()
    ):
        data["outcome"] = "fail"
    dump(directory / "result.json", data)
    return data


def show(directory):
    record = load(directory / "run.json")
    case = CASES[record["case"]]
    print(f"Workspace: {directory / 'workspace'}")
    print(
        f"Case: {record['case']} | {record['arm']} / "
        f"{record['variant']} | {record['model']}"
    )
    if record["arm"] == "baseline":
        print("Use the built-in Copilot agent, not a harness agent.")
    else:
        print("Start with:", case.get("agent", "strategizer"))
    print("Prompt:\n" + record["prompt"])
    if case.get("rubric"):
        print("Operator-only rubric:\n" + case["rubric"])
    print(
        "Scored"
        if (directory / "result.json").exists()
        else "Unscored; resume this workspace if interrupted."
    )


def status(runs):
    print("run | case | arm/variant | model | VS Code | outcome | process | turns | minutes")
    for f in sorted(Path(runs).glob("*/run.json")):
        r = load(f)
        final = f.with_name("result.json")
        data = load(final) if final.exists() else {}
        process = data.get("harness_process", {})
        process_summary = (
            "fail"
            if any(v["status"] == "fail" for v in process.values())
            else "pass" if process else "-"
        )
        print(
            f"{f.parent.name} | {r['case']} | {r['arm']}/{r['variant']} | {r['model']} | "
            f"{r['vscode']} | {data.get('outcome', 'unscored')} | {process_summary} | "
            f"{data.get('turns', '-')} | {data.get('minutes', '-')}"
        )


def compare(first, second):
    if first == second:
        raise ValueError("Choose two distinct scored runs.")
    a, b = (load(d / "result.json") for d in (first, second))
    mismatches = [
        k for k in ("case", "suite", "model", "vscode", "settings") if a[k] != b[k]
    ]
    if mismatches:
        raise ValueError("Not a matched comparison: " + ", ".join(mismatches))
    return {
        "case": a["case"],
        "model": a["model"],
        "vscode": a["vscode"],
        "settings": a["settings"],
        "suite": a["suite"],
        "runs": [
            {
                "id": directory.name,
                **{k: data[k] for k in (
                    "arm", "variant", "payload", "outcome", "turns", "minutes",
                    "harness_process", "notes",
                )},
            }
            for directory, data in ((first, a), (second, b))
        ],
        "delta_turns": b["turns"] - a["turns"],
        "delta_minutes": b["minutes"] - a["minutes"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runs", required=True, help="directory outside the source checkout"
    )
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list")
    sub.add_parser("status")
    create = sub.add_parser("start")
    create.add_argument("case", choices=CASES)
    create.add_argument("id")
    create.add_argument("--arm", choices=ARMS, required=True)
    create.add_argument("--model", required=True)
    create.add_argument("--vscode", required=True)
    create.add_argument("--settings", required=True)
    create.add_argument("--variant", default="default")
    sub.add_parser("show").add_argument("id")
    comp = sub.add_parser("compare")
    comp.add_argument("first")
    comp.add_argument("second")
    grade = sub.add_parser("score")
    grade.add_argument("id")
    grade.add_argument("--turns", type=int, required=True)
    grade.add_argument("--minutes", type=float, required=True)
    grade.add_argument("--manual", choices=("pass", "fail", "unverified"))
    grade.add_argument("--evidence", default="")
    grade.add_argument("--notes", default="")
    args = parser.parse_args()
    try:
        if args.action == "list":
            for key, case in CASES.items():
                print(
                    key,
                    case["kind"],
                    "(harness only)" if case["kind"] == "protocol" else "(paired)",
                )
        elif args.action == "status":
            status(args.runs)
        elif args.action == "start":
            show(
                start(
                    args.runs,
                    args.id,
                    args.case,
                    args.arm,
                    args.model,
                    args.vscode,
                    args.settings,
                    args.variant,
                )
            )
        elif args.action == "show":
            show(run_path(args.runs, args.id))
        elif args.action == "compare":
            print(json.dumps(compare(
                run_path(args.runs, args.first), run_path(args.runs, args.second)
            ), indent=2))
        else:
            data = score(
                run_path(args.runs, args.id),
                args.turns,
                args.minutes,
                args.manual,
                args.evidence,
                args.notes,
            )
            print(json.dumps(data, indent=2))
            return 0 if data["outcome"] == "pass" else 1
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
