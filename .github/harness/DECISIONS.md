# Decisions

## 2026-11-21 — Consolidate 11 agents into 3 phase agents + 3 helpers
Why: the old flow was ~6 agent-to-agent hops with 8 subagents. A production SRE agent grew to 50+ specialists, saw
failures past 4 handoffs, and rolled back to a few generalists. A 4-role team solved 72.2% vs 71.8% for the best single agent.
Removed: requirements-analyzer, validator, spec-writer, change-planner, code-applier, verifier (each was a step of its
parent's reasoning, or a command runner). Kept: explorer (renamed code-analyzer), standards-discoverer.
Sources: Microsoft Azure SRE Agent; Marmelab 2026 (citing Agyn).

## 2026-11-21 — Exact line numbers replaced by anchors
Why: with several edits per file, line numbers are wrong after the first edit.

## 2026-11-21 — "Dumb coder" relaxed to bounded self-repair
Why: the loop of act, run an oracle, repair, repeat is the pattern with production evidence at scale.
Bound: 3 attempts, inside `allowed_files`, logged. REVERT if evals show scope creep.
Sources: OpenAI harness engineering; Vercel verification contract.

## 2026-11-21 — Files, not chat, carry state between phases
Why: agents only see what is in context or the repo; file state also survives rate limits and new chats.
Sources: OpenAI (repository as system of record); Microsoft (filesystem as the agent's world).

## 2026-11-21 — Reviewer kept, but grounded in an oracle and independent of the Coder
Conflict in sources: one ablation found an added reviewer lowered success 8%; others find separate evaluators beat
self-evaluation. Resolution: keep one reviewer that sees only brief, plan, diff and script output. MEASURE before trusting.

## 2026-11-21 — Prose rules paired with scripts
Why: only ~4-16% of written security rules had a matching built-in control in a study of 481 CLAUDE.md files.
Sources: arXiv 2608.23550; Marmelab.

## 2026-11-21 — Stale `model:` pins removed
Why: gpt-4o / gpt-4o-mini pins date from Oct 2025. Controls that compensate for a model's weaknesses rot as models improve.

## 2026-11-21 — `ask`: a user-facing read-only guide, separate from `explorer`
Why: `explorer` is a subagent that returns pointers to other agents. Users need cited, evidence-labelled answers about
configuration and behaviour. Different audience, different output, so a separate agent. Tools are `search`, `read`, `agent`
only; lint forbids `edit` and `execute`, so "without changing it" is enforced, not requested.
Sources: Vercel (read-only explorer, context isolation); Marmelab (restrict subagent tools).

## 2026-11-21 — Rule capture: deterministic detection, model judgement, human approval
Why: durable user rules were lost when they appeared only in chat. Detection is a hook plus a regex heuristic, which is
cheap and does not depend on the model remembering. Judgement and placement are the rule-curator's. Nothing changes without
an explicit `apply`. Prefer a script or frontmatter control over prose.
Limits: the heuristic is English-only and will miss rules phrased without signal words; the hook only logs, because I
could not confirm that Copilot hook output can inject context. The in-chat flag is the fallback.
Sources: Marmelab (every control needs an incident and an expiry; generated context hurts); arXiv 2608.23550 (prose rules
are rarely backed by a control).

## 2026-11-21 — Proposal lifecycle keeps rejected proposals
Why: a record of declined rules stops the same rule being proposed repeatedly. Pending proposals expire after 30 days.

## 2026-11-21 — Reading pass 2: what was read, and what it changed
Read directly: Vercel lessons "Descriptions That Work", "Structuring Agent Instructions", "Explorer Subagent",
"Structured Questions", "Fast Context Understanding" (plus "Why Delegate", "Verification Contract" earlier).
Read via a secondary summary only (ZenML LLMOps Database): the Microsoft Azure SRE Agent article. The primary page
returns no body. Its figures are self-reported by Microsoft; treat them as one team's experience.
NOT read: Vercel modules 4, 7, 10; "Approval Config", "Todo Tool", "Skills System", "Pruning Old Results",
"Tool Output Design", "Extension Points", "Hard-Won Lessons".

## 2026-11-21 — Agent descriptions are a routing contract
Why: in Vercel's tests, models drift toward the most general option ("bash gravity") unless descriptions say both when
to use a tool and when not to. In Copilot the `description` plays that role for subagent routing. Lint requires
"Use when/for" and "Not for", and a 350-char cap because descriptions are loaded on every request.
Also found while checking: a bare ": " in a plain YAML value is invalid and can break loading; lint now catches it.

## 2026-11-21 — Ambiguity protocol added to the strategizer
Why: "models will not ask on their own". Scripted as search, ask (max 3, numbered options, recommended default, end the
turn), act, with one example of each case. Specific tasks are told not to ask, to avoid over-asking.
Source: Vercel "Structured Questions". Cost: asking uses a turn, which matters on a free tier; the "cheap to reverse"
exception keeps it rare.

## 2026-11-21 — Large output is data, not context
Why: Microsoft's agent hit a 200,000-token log row; their fix was to write large outputs to files and inspect them
on demand. `verify.py` now saves each gate's full output, reports a 40-line tail plus up to 10 error lines, and
agents are told to grep the saved log. Early compiler errors scroll off a pure tail, so error lines are pulled out too.

## 2026-11-21 — Explorer gets a step budget and must never return silence
Why: Vercel caps explorers at 5 steps and returns failures as text so the parent can react. Parents are told not to
repeat a question the explorer answered with "Unknown".

## 2026-11-21 — Skills still deferred
Why: Vercel and Microsoft both describe skills (names in context, full content on demand). I could not confirm how
Copilot skills interact with custom agents that have restricted `tools`, so nothing was added. Revisit after verifying.

## 2026-11-21 — CORRECTION: handoffs and `agents` are Local-harness-only
Reported by the user (handoffs did not work). Verified against VS Code docs: custom-agent file reference (11/18/2026),
subagents, hooks (10/28/2026). `handoffs`, `agents`, `argument-hint`, `advancedOptions` are Local-only; the Local
harness is deprecated and removed Feb 2027; the Copilot harness does not accept them. My earlier "verification" read a
doc snippet without checking which harness it described. That was the error.
Changes: removed those fields; lint now rejects them. Phases chain through a `Phase:` line in 02-progress.md and a
`Next:` line each agent prints; `phase.py status` shows where each plan is. Subagent control now uses
`disable-model-invocation` and `user-invocable` (the only controls in the Copilot harness).
Supersedes: "hop chain <= 4" lint (no machine-readable edges remain; the workflow still has 4 user-driven phases).
Also found: `target: github-copilot` refers to the Copilot CLOUD agent, not the Copilot harness in VS Code. Not used.
Also fixed: the reviewer was told to write 03-review.md but had no edit tool. It now writes only through `phase.py`.
Hooks: format confirmed (`.github/hooks/*.json`, `version: 1`, `userPromptSubmitted`, `timeoutSec`; output ignored for
that event, so log-only is correct). Removed the redundant PascalCase event, since event names select the payload format.
NOT verified: exact `userPromptSubmitted` payload fields (docs.github.com hooks reference not read), and whether hooks
run for every session target. Test with a disposable session.

## 2026-12-13 — Iteration: draft, critique, present, revise, approve (strategizer and planner)
Why: user feedback after real use: the strategizer was expected to be right the first time, and approval was
implicit (it set `Phase: plan` as soon as it wrote the brief). Now `Phase` stays put until an explicit "approve".
Revisions edit in place, are logged (`r<N>`), and lead with "What changed". `phase.py check` verifies structure and flags a
plan whose `brief_revision` no longer matches the brief. The planner got the same loop: it has the identical problem.
Reverses part of the 2026-11-21 decision that removed the strategizer's validator, which had no oracle. The `critic` is
different: fresh context, read-only, and grounded in the code (conflicts cite `path:symbol`). RISK: Marmelab cites an
ablation where an added reviewer lowered success by 8%. Measure before trusting; drop the critic if it only adds cost.
Cost on a free tier: one subagent call per first draft; skipped for one-criterion changes.

## 2026-12-13 — Portability: copy-and-track installer with an ownership model
Why: the harness is cloned into other repos, which exposed problems. Copied review dates would fail the target's CI;
the lint would fail on the target's own AGENTS.md; scripts left `__pycache__`; `scope_check` assumed `main` and silently
fell back to HEAD when the base ref was missing; rule-curator edited upstream-owned files, so updates would conflict;
there was no update path and nothing stopped a clobber.
Model: UPSTREAM-owned (agents, scripts, templates, hooks, harness README) tracked by hash in `.installed.json`;
PROJECT-owned (AGENTS.md, docs/rules/, gates.json, config.json, plans, proposals, cache) never overwritten.
Overlays (`docs/rules/agent-<name>.md`) replace in-place edits. Rules that need harness changes use `upstream-harness`.
Not taken: git subtree/submodule (heavier, and hooks/agents must live at fixed paths); user-level agent folders (scripts
still need to be in each repo); agent plugins (not read; revisit if they can ship scripts and hooks).
Precaution, unconfirmed: README moved out of `.github/agents/` because VS Code may list stray markdown there as agents.

## 2026-12-13 — Discovery redesigned: standards-discoverer now builds an evidence-based project profile
User feedback: the discoverer did not find what kind of project this is (AUTOSAR and its release, MISRA, ISO 26262,
how code is usually structured). It only found build/test/lint commands, which was too narrow, and it was a hidden
subagent the user could not run. Both were my design errors.
Design: a deterministic scanner gathers evidence (languages, layout, naming, most-included files, catalog signals with
raw version tokens, standard-like references the catalog does not know). The agent investigates, classifies findings as
confirmed / claimed / inferred / unknown, asks at most 3 questions, and writes `docs/rules/project-profile.md` through a
validating script. The user confirms. The agent is now runnable by the user AND callable by other agents (draft mode).
Domain-neutral: knowledge lives in a data catalog (about 60 entries incl. web, infra, medical, rail, avionics) that projects
extend with `signatures.local.json`; unknown standards surface via a generic ISO/IEC/IEEE/RFC reference detector.
Anti-hallucination controls are mechanical: cited evidence must exist, versions must appear in the evidence, documents
alone cannot confirm a finding, and the agent may not map a version token to a release from memory.
Performance: a regex alternation of anchors cost 5.0s of 6.0s on 600 files; plain substring tests cut the scan 4.5x.
Limits: keyword/regex based and English-only; a standard with no catalog entry and no ISO/IEC-style number is found only
if the agent notices it while reading; the validator checks that evidence exists and contains the version, not that the
agent interpreted it correctly. Hash drift is coarse by design. Profile quality still needs behavioural evals.

## 2026-12-19 — Merge review: align discovery, verification and evaluations
Both feature branches were integrated locally. The evaluator incorrectly failed a correct coding result when the
strategizer's discovery subagent created a legitimate draft profile. It now distinguishes that artifact from
application scope, checks its draft state separately, and adds a discovery-only case with a claimed vs configured
standard distinction. No change to tool access or the number of agents.
Reproduced profile defects: harness catalog accepted as evidence, a deleted citation staying FRESH when the coarse
facts did not change, and an opt-in vendored scan immediately becoming STALE. Evidence validation now applies the
scan's file policy, verifies the exact cited line/version, and fingerprints the cited material. The scan excludes
missing tracked files and symlinks; empty successful Git listings no longer fall back to a walk of ignored files.
A 90-entry local catalog produced 185 summary lines despite the bounded-output promise; show at most 20 signals and
keep the complete cache. Recover malformed scan-cache JSON by rescanning; reuse valid scan metadata on write.
The writer rejects oversized drafts before overwriting, and confirmation refuses stale evidence. Existing profiles
need a one-time refresh to gain evidence tracking; edits to cited material can intentionally trigger refresh even
when unrelated scan facts stay stable. This is not a proof of semantic correctness or actual standards compliance.
The discoverer had an early FRESH exit before refreshing commands and asked questions before saving state; reorder
those steps. Reuse an existing draft instead of rediscovering it per task, and treat only confirmed findings in a
user-confirmed profile as obligations. Corrected the control register's stale subagent list and clarified that checked-after-action scope and advisory
reviewer shell restrictions are not permission enforcement. Prompt behaviour still needs real Copilot trials.
Defer adding skills, model
pins or more agents until those trials establish a need.
