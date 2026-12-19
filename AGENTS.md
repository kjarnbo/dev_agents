# dev_agents — map for agents working on this repo

This repo IS a harness for GitHub Copilot in VS Code, installed into other repos with `install.py`. Phase agents:
strategizer, planner (both iterate with the user until approval), coder, reviewer. Subagents: explorer, critic,
standards-discoverer. Also `ask` (read-only Q&A) and `rule-curator`. This file is a map, not a manual.

## Where things live
- `install.py` — installs/updates the harness in another repo (source-only, never copied). `README.md` explains it
- `.github/agents/*.agent.md` — the nine agents (flat folder; nothing but `*.agent.md` may live here)
- `.github/hooks/` — hook config; `rule-signals.json` logs rule-like prompts
- `.github/harness/proposals/` — rule proposals (pending / applied / rejected)
- `.github/harness/CONTROLS.md` — every control, why it exists, how it is enforced, when to re-justify it
- `.github/harness/DECISIONS.md` — dated decisions and the evidence behind them
- `.github/harness/templates/` — brief, plan, progress, review templates (placeholders are `[[like this]]`)
- `.github/harness/catalog/signatures.json` — data catalog driving project discovery (edit data, not code)
- `.github/harness/seed/` — files seeded into a target repo once (AGENTS.md); source-only
- `.github/harness/scripts/` — verify, scope_check, standards_cache, profile_scan, rule_signals, phase, artifact_check, harness_lint (stdlib)
- `.github/harness/tests/` — tests for the scripts and the lint
- `evals/` — source-only behavioural evaluations, fixture grading and run instructions
- `.github/harness/README.md` — user guide; it is installed into target repos, so write it for them

## Commands (run before finishing any change here)
- `python .github/harness/scripts/harness_lint.py`
- `python -m unittest discover -s .github/harness/tests -v`

## Rules for changing the harness
1. Add a control only in response to an observed failure. Record that failure in CONTROLS.md and DECISIONS.md.
2. Prefer a script or a frontmatter restriction over a prose rule. Prose is advisory; mark it `advisory` in CONTROLS.md.
3. Every script rule gets two tests: one where it must fire, one where it must not.
4. Keep this file at 100 lines or fewer and each agent body at 90 lines or fewer (the lint enforces both).
5. Never pin a `model:` in agent frontmatter without an eval that justifies it.
   Target the Copilot harness only: no `handoffs`, `agents`, `argument-hint`, `advancedOptions` (Local-only, deprecated).
6. Remove a rule before adding a new one when they overlap.
7. A user-stated rule goes through `rule-curator`: propose, user approves, then apply. Never edit rules directly.
8. Agent `description` = what it does. `Use when ...`. `Not for ...`. Max 350 chars, no bare `: ` (quote it).
9. Everything under `.github/` is either upstream payload (installed into targets, listed in `install.py`) or
   maintenance (tests, CONTROLS, DECISIONS, seed, proposals, workflows). A new file must be classified; a test fails if not.
10. Never write project-specific content into payload files. Targets customize via `docs/rules/` overlays.
11. Discovery must be evidence-based and domain-neutral: add catalog entries (with samples), never hardcode a domain in
    agent prose or scripts. A discovery claim without checkable evidence is not allowed.
12. Scripts must not leave files in a target repo: no `__pycache__` (set `sys.dont_write_bytecode`), no writes outside
    `.github/cache/`, `docs/exec-plans/`, `.github/harness/proposals/`, or the discovery profile at
    `docs/rules/project-profile.md`.

## Resuming interrupted work
Work state lives in files, not in chat. Active work is in `docs/exec-plans/active/<date>-<slug>/`;
`02-progress.md` there is the resume point, and its `Phase:` line names the next agent.
Run `python .github/harness/scripts/phase.py status` to see where each plan is, then pick that agent and say "resume".
