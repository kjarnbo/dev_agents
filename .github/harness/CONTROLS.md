# Controls register

Every control exists to stop a specific failure. When the model stops making that mistake, the control is pure cost:
re-justify it with evidence by its review date, or delete it. `harness_lint.py` fails once a date has passed.

`Enforcement`: `frontmatter` restricts named Copilot tools; `script` checks deterministically when invoked;
`advisory` is prose only. An agent with `execute` can still write via the shell unless external permissions prevent it.
Post-change scope checks detect violations; they are not a pre-write deny rule.

| Control | Why (failure it prevents) | Enforcement | Review by |
|---|---|---|---|
| Explorer, reviewer, discoverer have no `edit` tool | An exploring agent "helpfully" fixes code it was only meant to read | frontmatter + harness_lint | 2027-02-21 |
| Coder may touch only plan `allowed_files` | "Do not deviate from the spec" as prose is not enforced | script: scope_check.py | 2027-02-21 |
| No agent work on main/master | Direct edits to the default branch are hard to undo | script: scope_check.py | 2027-02-21 |
| Gates run fixed order, fail fast, pre-existing failures flagged | Agents claim "tests pass" without running them, or blame themselves for old failures | script: verify.py | 2027-02-21 |
| Standards cache stores verified commands and pointers, invalidated by file hash | Generated prose context lowers success and cost more; calendar expiry misses real changes | script: standards_cache.py | 2027-02-21 |
| AGENTS.md at most 100 lines; agent bodies at most 90 | Oversized instruction files crowd out the task and rot | harness_lint | 2027-02-21 |
| Coder repair limit of 3 attempts, then stop | Unbounded self-repair loops burn quota and drift out of scope | advisory (reviewer checks progress log) | 2027-02-21 |
| Reviewer ignores Coder narrative | Self-evaluation is biased toward approving own work | advisory | 2027-02-21 |
| `ask` and `explorer` have no `execute` tool; `ask` also has no `edit` | Exploring must never change the codebase, even by running a command | frontmatter + harness_lint | 2027-02-21 |
| Rule-like prompts are detected by a hook and logged to a git-ignored file | Relying on each agent to notice a durable rule means it gets missed | script: rule_signals.py via .github/hooks (hook support unverified in your VS Code build) | 2027-02-21 |
| Phase agents flag possible rules at the end of a reply | Fallback when hooks are off | advisory | 2027-02-21 |
| Rules change only via a proposal the user approves (`apply <slug>`) | Auto-edited instructions bloat and rot; generated context lowers success | advisory (rule-curator) + proposal lint | 2027-02-21 |
| Pending proposals expire after 30 days; applied rules carry a review-by date | Proposal pile-up and stale rules | harness_lint | 2027-02-21 |
| Rule application edits only the proposal's `allowed_files` | An approved rule should not widen into unrelated edits | script: scope_check.py (curator must run it) | 2027-02-21 |
| Hook configs must be valid and point at existing scripts | A dead hook fails silently | harness_lint | 2027-02-21 |
| Agent descriptions follow "what. Use when. Not for." and stay under 350 chars | Weak descriptions make models pick the most general agent; descriptions load on every request | harness_lint | 2027-02-21 |
| Frontmatter values must be valid YAML (no bare `: ` or ` #`) | A description with a colon can silently break agent loading | harness_lint | 2027-02-21 |
| Gate output is bounded in context; full logs saved to disk; early error lines surfaced | Large outputs exhaust context, and build errors scroll off a tail | script: verify.py | 2027-02-21 |
| Agents search before reading, ask before guessing, add no dependencies unasked | Models guess instead of asking and read files "just in case" | advisory | 2027-02-21 |
| `tools` always an explicit list of valid Copilot aliases; `agent` tool only for strategizer, planner, ask | Omitted `tools` grants everything; delegation should exist only where needed | harness_lint | 2027-02-21 |
| Only `explorer`, `critic` and `standards-discoverer` can be invoked as subagents; every other agent sets `disable-model-invocation: true` | The Copilot harness has no `agents` allow-list, so invocability flags are the only subagent control | harness_lint | 2027-02-21 |
| No Local-only frontmatter (`handoffs`, `agents`, `argument-hint`, `advancedOptions`) | Local harness is deprecated (removed Feb 2027) and the Copilot harness ignores or rejects these | harness_lint | 2027-02-21 |
| Phases chain through the `Phase:` line in 02-progress.md; the reviewer writes only 03-review.md and the Phase via `phase.py` | No handoff buttons exist in the Copilot harness; reviewer has no edit tool | script: phase.py; advisory that the reviewer uses only this write path | 2027-02-21 |
| Brief and plan must pass `phase.py check` (criteria have `verify:`, no `[[placeholders]]`, every criterion covered, no line-number anchors, plan matches the current brief revision) | Iteration makes drift likely: a revised brief can leave a plan implementing an outdated one | script: phase.py check (coder runs it before touching code; advisory that it runs) | 2027-02-21 |
| Brief and plan need an explicit `approve` before the next phase | An implicit approval meant the first draft was the only draft | script (check requires `status: approved`) + advisory (agents set it only on "approve") | 2027-02-21 |
| Installed copies skip CONTROLS/DECISIONS and only warn about AGENTS.md | Copied review dates would fail the target's CI; AGENTS.md belongs to the target | harness_lint (installed mode) | 2027-02-21 |
| Installer never overwrites files it does not own; local edits kept; conflicts saved as `.upstream` | Targets have their own agents and files; a blind overwrite destroys work | script: install.py | 2027-02-21 |
| Scripts do not write bytecode | `__pycache__` would pollute every target's `git status` | script + test | 2027-02-21 |
| `scope_check.py` detects the default branch and fails if the base ref is missing | A silent fallback to HEAD hid committed changes in repos whose default is not `main` | script: scope_check.py | 2027-02-21 |
| Only `*.agent.md` files in `.github/agents/` | Precaution: VS Code may list other markdown there as agents (not confirmed in docs) | harness_lint | 2027-02-21 |
| Every file under `.github/` is classified as payload or maintenance | A forgotten payload file silently never reaches target repos | test: test_portability | 2027-02-21 |
| Discovery claims need checkable evidence: cited files must exist, a `confirmed` finding needs config/source/user evidence (not documents alone), a version must appear verbatim in the cited evidence | Models state plausible but unverified standards and versions; wrong safety assumptions are costly | script: profile_scan.py write-profile | 2027-02-21 |
| Scan and profile validation exclude harness/plan/profile files, symlinks, untracked Git-ignored files, and vendored files (unless opted in) | Merged review reproduced catalog self-citation; deleted or symlinked files also are not repo evidence | script + test | 2027-02-21 |
| Catalog entries and project-local signatures must carry samples that match and negatives that do not | Regexes silently rot or over-match (Basil/ASIL, silent/SIL, certificate/CERT) | harness_lint (via validate-catalog) | 2027-02-21 |
| The profile is a draft until the user says "confirm"; rewriting a confirmed profile resets it to draft | A discovered profile steers every agent; the user must own it | script: profile_scan.py confirm (freshness); advisory that the user explicitly confirms | 2027-02-21 |
| Profile freshness uses coarse scan facts plus citation hash and stored scan mode | A cited file was deleted while scan facts stayed FRESH; vendored scans were always STALE on recheck | script: profile_scan.py check | 2027-02-21 |
| Discovery stdout shows at most 20 signals; full scan remains in the cache | A 90-entry local catalog returned 185 lines; strong and weak signals remain inspectable on demand | script: profile_scan.py summarize | 2027-02-21 |
