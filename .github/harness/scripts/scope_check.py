#!/usr/bin/env python3
"""Deterministic scope guard: changed files must match the plan's allowed_files globs,
and work must not happen on a protected branch. Stdlib only. Exit 0 ok, 1 violation.
  python scope_check.py --plan docs/exec-plans/active/<slug>/01-plan.md
  python scope_check.py --plan ... --snapshot   once, BEFORE the first edit

The snapshot records a hash of every file that is already changed (uncommitted work, a fresh
harness install). Files still identical to their snapshot are not blamed on the coder.
"""

import argparse
import fnmatch
import hashlib
import json
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fm

PROTECTED = {"main", "master"}
SNAPSHOT = ".github/cache/scope-baseline.json"
MAX_SHOWN = 15  # bounded output: a flood of violations is itself a context problem


def git(root, *args):
    r = subprocess.run(
        ["git", *args], check=False, cwd=root, capture_output=True, text=True
    )
    return r.returncode, r.stdout.strip()


def config(root):
    """Optional project-owned settings: protected_branches, default_branch."""
    f = Path(root) / ".github" / "harness" / "config.json"
    try:
        return json.loads(f.read_text()) if f.exists() else {}
    except ValueError:
        return {}


def default_branch(root):
    rc, out = git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if rc == 0 and out:
        return out
    for name in ("main", "master", "develop", "trunk"):
        if git(root, "rev-parse", "--verify", "--quiet", name)[0] == 0:
            return name
    return None


def protected_branches(root):
    names = set(PROTECTED) | set(config(root).get("protected_branches", []))
    d = config(root).get("default_branch") or default_branch(root)
    if d:
        names.add(d.split("/", 1)[-1])
    return names


def resolve_base(root, base):
    """Return (ref, problem). 'auto' or empty means: detect the default branch."""
    if not base or base == "auto":
        base = config(root).get("default_branch") or default_branch(root)
        if not base:
            return None, (
                "Cannot detect the default branch. Set 'base:' in the plan, or "
                "'default_branch' in .github/harness/config.json."
            )
    if git(root, "rev-parse", "--verify", "--quiet", base)[0] != 0:
        return None, (
            f"Base ref '{base}' not found, so scope cannot be checked. "
            "Set 'base: auto' (or your default branch) in the plan."
        )
    return base, None


def changed_files(root, base):
    rc, mb = git(root, "merge-base", "HEAD", base)
    ref = mb if rc == 0 and mb else base
    files = set(git(root, "diff", "--name-only", ref)[1].splitlines())
    files |= set(
        git(root, "ls-files", "--others", "--exclude-standard")[1].splitlines()
    )
    return {f for f in files if f}


def file_hash(root, rel):
    f = Path(root) / rel
    return hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else "deleted"


def load_snapshot(root, plan_key):
    f = Path(root) / SNAPSHOT
    try:
        data = json.loads(f.read_text()) if f.exists() else {}
    except ValueError:
        return {}
    return data.get("files", {}) if data.get("plan") == plan_key else {}


def snapshot(root, plan_path, force=False):
    """Record already-changed files. Never overwrites an existing snapshot of the same plan."""
    root = Path(root).resolve()
    plan = Path(plan_path)
    plan = plan if plan.is_absolute() else root / plan
    key = plan.parent.relative_to(root).as_posix()
    meta, _ = fm.parse(plan.read_text())
    base, problem = resolve_base(root, meta.get("base"))
    if problem:
        return None, problem
    out = Path(root) / SNAPSHOT
    if not force and load_snapshot(root, key):
        return len(load_snapshot(root, key)), "kept"
    files = {f: file_hash(root, f) for f in changed_files(root, base)}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"plan": key, "files": files}, indent=2) + "\n")
    return len(files), "written"


def check(root, plan_path):
    root = Path(root).resolve()
    plan = Path(plan_path)
    plan = plan if plan.is_absolute() else root / plan
    meta, _ = fm.parse(plan.read_text())
    allowed = meta.get("allowed_files") or []
    if not isinstance(allowed, list) or not allowed:
        return [
            f"{plan.name}: no 'allowed_files' list in frontmatter. Planner must list every file (globs ok) the Coder may touch."
        ]
    base, problem = resolve_base(root, meta.get("base"))
    plan_dir = plan.parent.relative_to(root).as_posix() + "/"
    violations = []
    _, branch = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if branch in protected_branches(root):
        violations.append(
            f"On protected branch '{branch}'. Run: git switch -c agent/<slug> before editing."
        )
    if problem:
        return violations + [problem]
    baseline = load_snapshot(root, plan.parent.relative_to(root).as_posix())
    for f in sorted(changed_files(root, base)):
        if baseline.get(f) == file_hash(root, f):
            continue  # already changed when the run started, and untouched since
        if f.startswith(
            (plan_dir, ".github/cache/", ".github/harness/proposals/")
        ) or any(fnmatch.fnmatch(f, g) for g in allowed):
            continue
        violations.append(
            f"Out-of-scope change: {f}. Revert it (git checkout -- {f}) or stop and ask the Planner to amend allowed_files."
        )
    return violations


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", default=".")
    p.add_argument("--plan", required=True)
    p.add_argument("--snapshot", action="store_true")
    a = p.parse_args()
    if a.snapshot:
        n, state = snapshot(a.root, a.plan)
        if n is None:
            print("ERROR", state)
            return 1
        print(
            f"snapshot {state}: {n} pre-existing changed file(s) will not be blamed on the coder"
        )
        return 0
    v = check(a.root, a.plan)
    for line in v[:MAX_SHOWN]:
        print("VIOLATION", line)
    if len(v) > MAX_SHOWN:
        print(f"... and {len(v) - MAX_SHOWN} more (list truncated)")
    print("scope ok" if not v else f"{len(v)} violation(s)")
    return 1 if v else 0


if __name__ == "__main__":
    sys.exit(main())
