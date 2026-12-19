#!/usr/bin/env python3
"""Install, update and inspect this harness in another repository. Stdlib only.

Source-only tool: it lives at the root of dev_agents and is never copied into targets.

  python install.py install <target> [--dry-run]   first install, also seeds AGENTS.md if absent
  python install.py update  <target> [--dry-run]   pull upstream changes, never clobber local edits
  python install.py status  <target>               show drift without changing anything

Ownership: agents, scripts, templates, hooks and the harness README are UPSTREAM-owned and tracked in
<target>/.github/harness/.installed.json. Everything else (AGENTS.md, docs/rules/, gates.json, plans,
proposals, cache) belongs to the target project and is never overwritten. Tests, CONTROLS.md and
DECISIONS.md are maintenance artifacts of this repo and are not installed.

Per-file states: new, up-to-date, update (upstream changed, local untouched), local-changes (kept),
conflict (both changed: local kept, upstream written beside it as <file>.upstream), collision (an
untracked file already exists there: never overwritten), remove, orphan-modified, deleted-locally.
Exit 0 when nothing needs attention, 1 when a collision or conflict does.
"""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAYLOAD = (
    ".github/agents/*.agent.md",
    ".github/hooks/*.json",
    ".github/harness/scripts/*.py",
    ".github/harness/templates/*.md",
    ".github/harness/templates/*.json",
    ".github/harness/catalog/*.json",
    ".github/harness/README.md",
    ".github/cache/.gitignore",
)
SEEDS = {".github/harness/seed/AGENTS.md": "AGENTS.md"}
SNIPPET = ".github/harness/seed/AGENTS.snippet.md"
RECORD = ".github/harness/.installed.json"
ATTENTION = {"conflict", "collision", "orphan-modified"}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def payload_files(src):
    found = set()
    for pattern in PAYLOAD:
        found.update(p.relative_to(src).as_posix() for p in Path(src).glob(pattern))
    return sorted(f for f in found if "__pycache__" not in f)


def load_record(dst):
    f = Path(dst) / RECORD
    try:
        return json.loads(f.read_text()).get("files", {}) if f.exists() else {}
    except ValueError:
        return {}


def source_revision(src):
    def git(*args):
        r = subprocess.run(
            ["git", *args], check=False, cwd=src, capture_output=True, text=True
        )
        return r.stdout.strip() if r.returncode == 0 else ""

    rev = git("rev-parse", "--short", "HEAD")
    if not rev:
        return "unknown"
    return rev + ("+dirty" if git("status", "--porcelain") else "")


def classify(src, dst):
    """Return {relative path: state} for every payload file and every recorded orphan."""
    src, dst = Path(src), Path(dst)
    record, states = load_record(dst), {}
    files = payload_files(src)
    for rel in files:
        up, target, rec = sha(src / rel), dst / rel, record.get(rel)
        if not target.exists():
            states[rel] = "deleted-locally" if rec else "new"
            continue
        local = sha(target)
        if local == up:
            states[rel] = "up-to-date"
        elif rec is None:
            states[rel] = "collision"
        elif local == rec:
            states[rel] = "update"
        elif up == rec:
            states[rel] = "local-changes"
        else:
            states[rel] = "conflict"
    for rel, rec in record.items():
        if rel in files:
            continue
        target = dst / rel
        if target.exists():
            states[rel] = "remove" if sha(target) == rec else "orphan-modified"
    return states


def sync(src, dst, seed=False, dry_run=False):
    """Apply the plan. Returns {'states': ..., 'seeded': bool, 'snippet': str|None}."""
    src, dst = Path(src), Path(dst)
    states = classify(src, dst)
    record = load_record(dst)
    new_record = {}
    for rel, state in states.items():
        target = dst / rel
        if state in ("new", "update"):
            if not dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((src / rel).read_bytes())
            new_record[rel] = sha(src / rel)
        elif state == "up-to-date":
            new_record[rel] = sha(src / rel)
        elif state == "conflict":
            if not dry_run:
                Path(str(target) + ".upstream").write_bytes((src / rel).read_bytes())
            new_record[rel] = record[rel]
        elif state in ("local-changes", "deleted-locally", "orphan-modified"):
            if rel in record:
                new_record[rel] = record[rel]
        elif state == "remove" and not dry_run:
            target.unlink()
    result = {"states": states, "seeded": False, "snippet": None}
    if seed:
        for s_rel, d_rel in SEEDS.items():
            target = dst / d_rel
            if target.exists():
                result["snippet"] = (Path(src) / SNIPPET).read_text()
            else:
                result["seeded"] = True
                if not dry_run:
                    target.write_text((Path(src) / s_rel).read_text())
    if not dry_run:
        rec_file = dst / RECORD
        rec_file.parent.mkdir(parents=True, exist_ok=True)
        rec_file.write_text(
            json.dumps(
                {
                    "version": 1,
                    "source": source_revision(src),
                    "files": dict(sorted(new_record.items())),
                },
                indent=2,
            )
            + "\n"
        )
    return result


def report(result, dry_run):
    states = result["states"]
    verbs = {
        "new": "add",
        "update": "update",
        "remove": "remove",
        "conflict": "CONFLICT (local kept; upstream saved as <file>.upstream)",
        "collision": "COLLISION (existing file not owned by the harness; left alone)",
        "orphan-modified": "ORPHAN (removed upstream but you edited it; kept)",
        "local-changes": "keep (local edits)",
        "deleted-locally": "skip (you deleted it)",
    }
    prefix = "would " if dry_run else ""
    for rel, state in sorted(states.items()):
        if state != "up-to-date":
            print(f"{prefix}{verbs[state]}: {rel}")
    counts = {}
    for state in states.values():
        counts[state] = counts.get(state, 0) + 1
    print(
        "summary:", ", ".join(f"{n} {k}" for k, n in sorted(counts.items())) or "empty"
    )
    if result["seeded"]:
        print(f"{prefix}seed: AGENTS.md (TODO markers inside; fill them in)")
    if result["snippet"]:
        print("\nAGENTS.md already exists, so it was not touched. Consider adding:\n")
        print(result["snippet"])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["install", "update", "status"])
    p.add_argument("target")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    dst = Path(a.target).resolve()
    if not dst.is_dir():
        raise SystemExit(f"target '{a.target}' is not a directory")
    if dst == HERE:
        raise SystemExit("target is the harness source itself")
    if not (dst / ".git").exists():
        print("warning: target is not a git repository root; scope checks need git")
    dry = a.dry_run or a.cmd == "status"
    result = sync(HERE, dst, seed=a.cmd == "install", dry_run=dry)
    report(result, dry)
    return 1 if ATTENTION & set(result["states"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())
