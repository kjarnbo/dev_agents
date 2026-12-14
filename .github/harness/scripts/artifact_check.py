"""Structural checks for the brief and the plan. Stdlib only.

These make iteration safe: after any revision, the artifacts must still be complete,
testable, mutually consistent, and the plan must be based on the current brief revision.
Used by `phase.py check`. Placeholders in templates are written as [[like this]].
"""

import fnmatch
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fm

STATUSES = {"draft", "approved"}
BRIEF_SECTIONS = (
    "Goal",
    "Requirements",
    "Acceptance criteria",
    "Non-goals",
    "Open questions",
    "Revision log",
)
STEP_FIELDS = ("File", "Anchor", "Change", "Covers", "Check", "Commit")
VAGUE = (
    "fast",
    "quick",
    "robust",
    "user-friendly",
    "properly",
    "works well",
    "efficient",
    "better",
    "scalable",
    "intuitive",
)
PLACEHOLDER = re.compile(r"\[\[[^\]\n]+\]\]")
AC_LINE = re.compile(r"^\s*[-*]\s*(?:\[[ xX]\]\s*)?(AC\d+):(.*)$")
LOG_ENTRY = re.compile(r"^\s*[-*]\s*r(\d+)\b(.*)$", re.IGNORECASE)
LINE_REF = re.compile(r"\blines?\s+\d+\b|\b[\w./-]+\.\w+:\d+\b", re.IGNORECASE)


def sections(body):
    """Map '## Heading' -> list of lines beneath it."""
    out, key = {}, None
    for ln in body.splitlines():
        m = re.match(r"^##\s+(.*?)\s*$", ln)
        if m and not ln.startswith("###"):
            key = m.group(1)
            out[key] = []
        elif key is not None:
            out[key].append(ln)
    return out


def _int(v):
    try:
        return int(str(v).strip())
    except ValueError:
        return None


def _common(meta, secs, text, label, errors):
    """Checks shared by brief and plan: status, revision, placeholders, revision log."""
    if meta.get("status") not in STATUSES:
        errors.append(f"{label}: 'status' must be draft or approved.")
    rev = _int(meta.get("revision"))
    if rev is None:
        errors.append(f"{label}: 'revision' must be an integer.")
    for p in sorted(set(PLACEHOLDER.findall(text))):
        errors.append(f"{label}: unfilled placeholder {p}. Replace or delete it.")
    log = secs.get("Revision log")
    if log is None:
        errors.append(f"{label}: missing '## Revision log' section.")
        return rev
    nums, approved = [], False
    for ln in log:
        m = LOG_ENTRY.match(ln)
        if m:
            nums.append(int(m.group(1)))
            approved = approved or "approved" in m.group(2).lower()
    if not nums:
        errors.append(f"{label}: Revision log needs entries like '- r1 (date): ...'.")
    elif rev is not None and max(nums) != rev:
        errors.append(
            f"{label}: revision is {rev} but the latest log entry is r{max(nums)}. "
            "Log every revision."
        )
    if meta.get("status") == "approved" and not approved:
        errors.append(f"{label}: approved but no log entry says 'approved'.")
    return rev


def check_brief(text):
    """Return (errors, warnings, meta, ac_ids)."""
    errors, warnings = [], []
    meta, body = fm.parse(text)
    secs = sections(body)
    label = "00-brief.md"
    _common(meta, secs, text, label, errors)
    for name in BRIEF_SECTIONS:
        if name not in secs:
            errors.append(f"{label}: missing '## {name}' section.")
    ids = []
    for ln in secs.get("Acceptance criteria", []):
        m = AC_LINE.match(ln)
        if not m:
            continue
        ac, rest = m.group(1), m.group(2)
        if ac in ids:
            errors.append(f"{label}: duplicate {ac}.")
        ids.append(ac)
        if not re.search(r"\bverify:\s*\S", rest, re.IGNORECASE):
            errors.append(
                f"{label}: {ac} has no 'verify: <command or observation>'. "
                "A criterion nobody can check is not a criterion."
            )
        low = rest.lower()
        has_anchor = re.search(r"\d|`", rest)
        if not has_anchor and any(v in low for v in VAGUE):
            warnings.append(f"{label}: {ac} uses a vague word with no number.")
    if "Acceptance criteria" in secs and not ids:
        errors.append(
            f"{label}: no acceptance criteria like '- [ ] AC1: ... verify: ...'."
        )
    open_q = [
        ln for ln in secs.get("Open questions", []) if re.match(r"^\s*[-*]\s*\[ \]", ln)
    ]
    if meta.get("status") == "approved" and open_q:
        errors.append(
            f"{label}: approved with {len(open_q)} unresolved open question(s). "
            "Resolve each, or move it to Assumptions."
        )
    return errors, warnings, meta, ids


def _step_blocks(body):
    parts = re.split(r"^##\s+Step\s+(\d+)\b.*$", body, flags=re.MULTILINE)
    return [(parts[i], parts[i + 1]) for i in range(1, len(parts) - 1, 2)]


def check_plan(text, brief_meta, ac_ids):
    """Return (errors, warnings) for 01-plan.md against the current brief."""
    errors, warnings = [], []
    meta, body = fm.parse(text)
    secs = sections(body)
    label = "01-plan.md"
    _common(meta, secs, text, label, errors)
    b_rev = _int(brief_meta.get("revision"))
    based_on = _int(meta.get("brief_revision"))
    if based_on is None:
        errors.append(f"{label}: 'brief_revision' must be an integer.")
    elif b_rev is not None and based_on != b_rev:
        errors.append(
            f"{label}: based on brief r{based_on} but the brief is now r{b_rev}. "
            "The planner must review the plan against the current brief."
        )
    allowed = meta.get("allowed_files")
    if not isinstance(allowed, list) or not allowed:
        errors.append(f"{label}: 'allowed_files' must be a non-empty list.")
        allowed = []
    steps = _step_blocks(body)
    if not steps:
        errors.append(f"{label}: no '## Step N: title' sections.")
    covered, used = set(), set()
    for num, block in steps:
        tag = f"{label} step {num}"
        for field in STEP_FIELDS:
            if not re.search(rf"^- \*\*{field}\*\*:", block, re.MULTILINE):
                errors.append(f"{tag}: missing '**{field}**'.")
        fline = re.search(r"^- \*\*File\*\*:(.*)$", block, re.MULTILINE)
        for path in re.findall(r"`([^`]+)`", fline.group(1)) if fline else []:
            hits = [g for g in allowed if fnmatch.fnmatch(path, g)]
            used.update(hits)
            if not hits:
                errors.append(f"{tag}: {path} is not covered by allowed_files.")
        aline = re.search(r"^- \*\*Anchor\*\*:(.*)$", block, re.MULTILINE)
        if aline and LINE_REF.search(aline.group(1)):
            errors.append(
                f"{tag}: anchor uses a line number. Use unique text or a symbol."
            )
        cline = re.search(r"^- \*\*Covers\*\*:(.*)$", block, re.MULTILINE)
        for ac in re.findall(r"AC\d+", cline.group(1)) if cline else []:
            covered.add(ac)
            if ids_known(ac_ids) and ac not in ac_ids:
                errors.append(f"{tag}: covers {ac}, which is not in the brief.")
    for ac in ac_ids:
        if ac not in covered:
            errors.append(f"{label}: {ac} is not covered by any step.")
    for g in allowed:
        if g not in used:
            warnings.append(f"{label}: allowed_files entry '{g}' matches no step file.")
    return errors, warnings


def ids_known(ac_ids):
    return bool(ac_ids)


def check_folder(folder, stage):
    """stage: brief | plan | implement. Returns (errors, warnings)."""
    folder = Path(folder)
    bf, pf = folder / "00-brief.md", folder / "01-plan.md"
    if not bf.exists():
        return ["00-brief.md not found. The strategizer must write it first."], []
    errors, warnings, meta, ids = check_brief(bf.read_text())
    if stage == "brief":
        return errors, warnings
    if meta.get("status") != "approved":
        errors.append(
            "00-brief.md is not approved. The user must approve the brief first."
        )
    if stage == "plan" and not pf.exists():
        return errors, warnings
    if not pf.exists():
        errors.append("01-plan.md not found. The planner must write it first.")
        return errors, warnings
    pe, pw = check_plan(pf.read_text(), meta, ids)
    errors += pe
    warnings += pw
    if stage == "implement":
        pmeta, _ = fm.parse(pf.read_text())
        if pmeta.get("status") != "approved":
            errors.append(
                "01-plan.md is not approved. The user must approve the plan first."
            )
    return errors, warnings
