# Agent workflow for GitHub Copilot (VS Code)

Four phase agents you drive, helpers they call, a read-only `ask`, a `rule-curator`, and scripts for everything
a machine can check. This file ships with the harness; it is upstream-owned, so do not edit it in your repo.

```
strategizer ─▶ planner ─▶ coder ─▶ reviewer     (you switch agents; each prints "Next: ..." when its phase is done)
 draft ⇄ revise  draft ⇄ revise                  strategizer and planner iterate with you until you say "approve"
     │             │
     └─ explorer, critic (hidden subagents); standards-discoverer (also runnable by you)

docs/exec-plans/active/<date>-<slug>/   00-brief.md → 01-plan.md → 02-progress.md (Phase: ...) → 03-review.md
```

**Requires the Copilot harness** (Session Target: *Copilot*) and Python 3 on the machine running VS Code.
The Local harness is deprecated and removed in Feb 2027; its `handoffs` buttons do not exist in the Copilot harness.

| Agent | Job | Tools (least privilege) |
|---|---|---|
| `strategizer` | WHAT + acceptance criteria → `00-brief.md`; iterates until approved | search, read, edit, todo, agent |
| `planner` | HOW → `01-plan.md` (anchors, exact code, small green steps); iterates until approved | search, read, edit, todo, agent |
| `coder` | Validates both artifacts, then executes the plan; verifies each step; bounded self-repair | search, read, edit, execute, todo |
| `reviewer` | Independent check of the diff vs. acceptance criteria; never edits code | search, read, execute |
| `ask` | **You** explore the codebase: configuration, behaviour, impact. Cited answers, changes nothing | search, read, agent |
| `rule-curator` | Decides whether something you said is a durable rule; proposes where it goes | search, read, edit, execute |
| `critic` | Subagent: independent critique of a brief or plan against the code | search, read |
| `explorer` | Subagent: read-only scout; returns pointers, not file contents | search, read |
| `standards-discoverer` | **You or other agents**: discovers what kind of project this is (frameworks and versions, coding/safety/security standards, structure and naming) from evidence, plus verified build/test/lint commands | search, read, execute |

## Usage
1. Pick `strategizer`, describe the request. It drafts a brief, has the `critic` challenge it, and presents it with
   open questions and its assumptions. **Iterate**: reply with changes and it revises in place, logs each revision,
   and leads with *what changed*. Say **approve** when it is right.
2. Switch to `planner`, send **resume**. Same loop for `01-plan.md`. Say **approve**.
3. Switch to `coder`, send **resume**. It checks both artifacts first, then commits one step at a time on `agent/<slug>`.
4. Switch to `reviewer`, send **review**. Read `03-review.md`, then merge the branch.

Lost track? `python .github/harness/scripts/phase.py status` prints each plan's phase and which agent to pick next.
Each agent checks `Phase:` itself: if you pick the wrong one, it names the right one and stops.

## Changing your mind
- **Brief wrong after approval?** Tell the `strategizer` what changed. It reopens the brief (`status: draft`, new revision).
  The existing plan is then flagged stale (`brief_revision` no longer matches) until the `planner` re-checks it.
- **Plan feedback that is really a requirement change** is sent back to the `strategizer` by the `planner`.
- **Coder blocked?** It writes the blocker into `02-progress.md`, sets `Phase: plan` (or `brief`) and stops.
- `python .github/harness/scripts/phase.py check <plan folder>` validates the artifacts any time (criteria have
  `verify:`, no unfilled `[[placeholders]]`, every criterion is covered by a step, anchors are not line numbers).

## Discover what kind of project this is
Pick `standards-discoverer` and say "discover this project". It does not assume a domain: a deterministic scan
(`profile_scan.py`) gathers evidence, then the agent reads it and reports each finding with a status:
- **confirmed**: config or source evidence it read (a tool config enabling MISRA checks, ARXML files, version macros)
- **claimed**: only a README or comment says so (an ISO 26262 mention is not proof the code follows it)
- **inferred** (with its basis) or **unknown** (it looked and found nothing)

It also records how the code is organised: layout, file naming and module prefixes, the most-depended-on files, test
layout. Versions are copied verbatim from files; it will not map a schema number to a release from memory, and the
script rejects evidence that does not exist or a version that is not in the cited files. It asks you at most 3 questions
(for example the target safety level) and iterates until you say **confirm**. The result is `docs/rules/project-profile.md`
(commit it; agents consult relevant parts). `profile_scan.py check` tells you when the repo has drifted from it.
Vendored folders are excluded by default; opt in during discovery if needed. The stored scan mode is reused by
freshness checks. The harness's own files, plans and the profile never count as evidence. The profile remains a draft
until you confirm it; draft, claimed, inferred and unknown findings are pointers/questions, not binding obligations.
Freshness checks also fingerprint the actual cited evidence; an existing profile without evidence tracking must be
refreshed once after updating. A changed citation is a warning to revisit it, not evidence that the whole project changed.
If the signal summary is truncated, the full scan is saved in `.github/cache/profile-scan.json`; inspect relevant entries.
Standards the catalog has never heard of still surface as "standard-like references" for the agent to interpret.
To teach it your domain, add signatures to `.github/harness/signatures.local.json` (same format as
`.github/harness/catalog/signatures.json`; every entry needs a sample that must match, and `harness_lint.py` checks it).

## Explore without changing anything
Pick `ask`: "where does X get its default?", "how does Y work end to end?", "what depends on Z?".
Answers lead with the result, then a `path:symbol` trace, each claim marked Confirmed, Inferred or Not found.
It has no edit or execute tools. To make a change, switch to `strategizer` and describe it.

## Rules: capture, propose, approve
If you say something durable ("always...", "never...", "from now on...", "we use..."), it is caught two ways:
a hook (`.github/hooks/rule-signals.json`) logs rule-like sentences to `.github/cache/rule-candidates.jsonl`,
and phase agents end a reply with a "Possible general rule" line. Neither changes any rule.
Switch to `rule-curator` and say "review candidates". It classifies each (rule / one-off / unclear), checks
duplicates, picks a destination, and writes `.github/harness/proposals/<date>-<slug>.md`.
You then say `apply <slug>` or `reject <slug> <reason>`.

## Project rules without editing the harness
Agents, scripts, templates and hooks are **upstream-owned**; local edits make updates conflict. Put your own rules here:
- Project conventions: `docs/rules/<topic>.md`, indexed from `AGENTS.md`.
- Behaviour of one agent: `docs/rules/agent-<name>.md` (every agent reads its own overlay file if it exists).
- Domain signatures for discovery: `.github/harness/signatures.local.json` (extends or overrides the catalog).
- Build/test commands: `.github/harness/gates.json` (`[{"name":"build","command":"make"}, ...]`, fastest first).
- Branch names: `.github/harness/config.json` (`{"protected_branches": ["release"], "default_branch": "develop"}`), optional.
A rule that needs the harness itself to change gets destination `upstream-harness`: carry that proposal to dev_agents.

## If you hit a rate limit or lose the chat
State is in files. Run `phase.py status`, start a new chat, select the agent it names, say **"resume"**.
It reads `02-progress.md` and continues. Fewer subagent calls also means fewer requests per run.

## Deterministic checks and tool restrictions
- Tool lists per agent: helpers cannot edit; only strategizer, planner and ask hold the `agent` tool.
- Only `explorer`, `critic` and `standards-discoverer` can be invoked as subagents (`disable-model-invocation`).
- `phase.py`: the `Phase:` state machine, artifact checks, and the intended reviewer write path (`03-review.md`).
- `scope_check.py`: detects changes outside the plan's `allowed_files` and work on a protected branch; fails loudly if
  the base branch is not found.
- `verify.py`: gates in order, fail fast, pre-existing failures reported separately, bounded output, full logs on disk.
- `standards_cache.py`: verified commands + pointers, invalidated by content hash.
- `profile_scan.py`: evidence scan, catalog self-validation, and profile validation (evidence must be within scope; a version must
  appear verbatim in its citation; documents alone cannot make a finding `confirmed`).
- `rule_signals.py`: deterministic rule detection (hook) and candidate bookkeeping.
- `harness_lint.py`: valid Copilot-harness frontmatter, routing-contract descriptions, valid proposals and hooks.

Scripts check state when invoked, not before every tool call. A role with `execute` can still write through shell
commands; the tool lists do not constitute an OS sandbox. The user's explicit approval/confirmation, reviewer
independence and write path, repair limit, brief and plan quality and rule flag are partly or wholly advisory.

## Updating
Run `python install.py update <this repo>` from a dev_agents checkout. Untouched files update; files you edited are kept
and the upstream version is saved beside them as `<file>.upstream`. `python install.py status <this repo>` shows drift.
