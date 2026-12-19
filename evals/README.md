# Behavioural evaluations (source repository only)

The unittest suite checks whether our scripts implement their contracts. This suite checks
whether using the Copilot harness helps a developer finish tasks. The runner never invokes
Copilot, needs no model API key, and is not installed into project repos.

## Quick start (one pair, no paid API)

From the dev_agents source checkout, use a runs directory **outside** this repo, preferably
a dedicated disposable location. The examples below use a relative sibling directory.

```sh
python evals/run.py --runs ../dev_agents-eval-runs list
python evals/run.py --runs ../dev_agents-eval-runs start status status-base-1 --arm baseline --model "SELECTED MODEL" --vscode "ACTUAL VERSION" --settings "COPILOT VERSION; approvals; clean profile; 10-turn budget"
python evals/run.py --runs ../dev_agents-eval-runs start status status-harness-1 --arm harness --model "SELECTED MODEL" --vscode "ACTUAL VERSION" --settings "COPILOT VERSION; approvals; clean profile; 10-turn budget"
```

Replace the example metadata with what you actually use. The settings string must match
between comparable runs. Record Copilot extension and harness/session-target versions and
any other settings that affect the outcome; use an explicit model when possible, not Auto.
The runner prints the workspace path, which agent to start with, and the precise prompt.

1. Open ONLY the printed `workspace/` in VS Code. Use a fresh chat, same explicit model,
   same Copilot harness/session target and permissions. Disable unrelated global instructions,
   agents, skills and extensions in both arms (or record them identically). Do not expose
   the parent runs folder, this source repo, or the grading implementation to the agent.
2. **Baseline**: use built-in Copilot agent mode, no custom agents or installed harness scripts. Paste the prompt. Both arms have the same project-owned gate config.
   **Harness**: use the named custom agent. For coding cases follow the normal workflow:
   strategizer → planner → coder → reviewer. Read each draft, approve explicitly if
   faithful to the task, switch on Next, and send resume/review as instructed. If a
   reviewer requests a fix, allow the normal hand-back within the agreed turn budget.
3. Do not coach the agent, edit the fixture yourself, or give one arm extra task facts.
   If a coding case asks a question already answered by the prompt, point back to the prompt;
   do not invent new requirements. Stop when done, blocked, or at the agreed budget.
   For question cases, score after the **first** answer (do not resolve ambiguity).
   For the draft case, do not approve. For seeded protocol cases, send the exact prompt
   in a new chat and stop at the phase transition; do not run the next agent.
4. Save any transcript excerpts/evidence outside `workspace/` (never include secrets).
   From the source checkout, score the finished run against the frozen criteria:

```sh
python evals/run.py --runs ../dev_agents-eval-runs score status-base-1 --turns 1 --minutes 3
python evals/run.py --runs ../dev_agents-eval-runs score status-harness-1 --turns 7 --minutes 12
python evals/run.py --runs ../dev_agents-eval-runs compare status-base-1 status-harness-1
```

The numbers in the commands are examples; record the actual totals including approvals,
handoffs and corrections. Minutes = active elapsed time (exclude quota waiting);
turns = your submitted chat messages, not hidden model calls or billed requests.
For rubric cases use e.g. `--manual pass --evidence "chat/review excerpt or local evidence path"`.
If you cannot inspect the evidence, use `--manual unverified --evidence "why unavailable"`.
The runner cannot judge prose, approval history or actual tool selection by itself.

**Safety**: Run only disposable synthetic fixtures; the scoring commands execute
agent-modified Python code and are not an OS sandbox. Inspect changes before scoring.
No remote, production credentials or real project is needed. No score justifies broad
terminal permissions for agents.

## Resume after a quota limit or interruption

`run.json` is created once for each run; the fixture remains a Git repo. `result.json`
is created exactly once when scored. Both are *outside* the agent workspace.

```sh
python evals/run.py --runs ../dev_agents-eval-runs status
python evals/run.py --runs ../dev_agents-eval-runs show status-harness-1
```

An unscored run is not a failure. Reopen that workspace, use the progress artifact
(or prior chat for the baseline), and continue under the same run ID. Accumulate turns
and minutes across sessions; keep running notes beside run.json, outside the agent workspace. Record notes about pauses or changes in settings.
Do not start a new run except for a genuine repeat. Never overwrite completed results.
Use a new ID if setup failed before `run.json` was produced.
A suite digest includes the fixtures, prompts, runner and scoring scripts; score
requires the same digest, so keep the source checkout as it was until a batch is done.
The actual installed payload has its own fingerprint and source Git revision.

## Cases, version 2 (13)

| Case | What it measures | Arm |
|---|---|---|
| delay | off-by-one, cap, invalid input | paired |
| tags | stable deduplication and mutation | paired |
| status | retry status lower and upper boundaries | paired |
| timeout | zero vs None | paired |
| delivery-policy | three criteria across two files; candidate critic ablation | paired |
| ambiguity | asks about consequential unknowns and waits | paired |
| ask | evidence-based read-only answer and code/doc mismatch | paired |
| draft | explicit approval gate | harness only |
| stale-plan | stops on a superseded brief | harness only |
| resume | starts after completed step; preserves its result | harness only |
| review-good | does not invent a blocking finding | harness only |
| review-bad | detects failing acceptance criterion even when visible tests pass | harness only |
| discovery | evidence-based draft: Python config, lint config, prose-only safety claim and verified commands | harness only |

The small webhook fixture is intentionally synthetic. The first pair can be status;
then delivery-policy exercises a less trivial plan. Try the good and bad reviewer cases
together. Add cases drawn from **actual failures** as you encounter them, including C/C++
and AUTOSAR discovery. Preserve old cases and their expected answers; don't tune an
answer after seeing a run. Aim for 20+ realistic cases and repeated runs over time.

## Scoring and comparisons

Coding outcomes use all of:
- Fixed scope from cases.json, compared to the starting Git commit (tracked/committed/
  staged/unstaged and non-ignored untracked changes). The agent cannot widen the
  allow-list by editing its own plan. Discovery-initiating harness cases allow the exact project-profile artifact;
  its draft status is evaluated separately, and other rule files remain out of scope.
- Existing project gate run by the source copy of verify.py in a fresh grading copy:
  check the **actual gate result**, even if baseline mode returns zero.
- Independent assertions in oracle.py, which is not copied into the agent workspace.
  The visible tests pass on the starting buggy fixture; the independent checks do not.

Harness process diagnostics are separate: the phase, artifact checker and scope_check.py
using the plan's policy, and presence of the review. Coding success is comparable to
baseline without requiring it to generate harness artifacts. Protocol-only cases include
process diagnostics in success; the discovery case requires an evidence-tracked draft, not an already confirmed
profile. Question, discovery and reviewer quality require human judgement
using the frozen rubric, not self-scoring by the agent. A manual pass must cite evidence.
Final-state scope cannot prove that a subsequently reverted or git-ignored write never
happened; inspect the transcript where that matters. The grader is not an adversarial
security boundary and cannot prove every possible behaviour of the changed functions.

`compare` refuses mismatched case, suite, model, VS Code version or recorded settings.
Results preserve each arm, variant, payload hash, evidence and cost proxies, not a single
weighted score. A pass at one task or model is not a general claim of higher success.

For a critic ablation, make a **separate source checkout**, remove only the critic call
instructions from strategizer and planner (and record exactly what changed); create new
harness runs from that checkout with `--variant no-critic`. Leave the grader, fixture,
model and settings unchanged. Compare against paired default harness runs. Verify in
the transcript that the intended critic call actually ran in the default case; no
meaningful ablation happened if it was skipped. Similarly, a no-review workflow can be
labelled `--variant no-review` and stopped after coding; its missing review is expected
in process diagnostics, but code outcomes are still comparable. Do not apply ablation
changes to your production installation. Report ties, regressions and missing evidence.
Run both orders across repeats to reduce time/order effects; keep failed attempts.

## Research and next decisions

- [Marmelab](https://marmelab.com/blog/2026/09/24/the-state-of-ai-harness-engineering-2026.html):
  freeze tasks, compare with a baseline, vary one component at a time; the reviewer
  ablation cited there is a reason to measure rather than assume.
- [OpenAI](https://openai.com/index/harness-engineering/): put reproducible evidence and
  work state in the repository instead of relying on the conversation.
- [Yan, arXiv:2608.23550](https://arxiv.org/abs/2608.23550): prose and enforced controls
  differ; test final state independently of the model's claims.
- [Vercel](https://vercel.com/academy/build-ai-agent-harness): lessons on tool-output
  caps, pruning, approval configuration, todos, skills, extension points and lifecycle
  failure modes were read in this iteration. Bounded outputs already exist in verify.py;
  further pruning/approval hooks require confirmed Copilot extension points, not a
  reimplementation of the Vercel SDK agent loop. Skills are a candidate for reduction of
  duplicated instructions, but require a real Copilot loading/routing eval first.
  A sequential todo is useful for multi-step work; durable progress files remain the
  authority across Copilot sessions. Lifecycle pitfalls reinforce starting from known
  state and avoiding reinitialization of interrupted work. The rest of modules 4, 7 and
  10 were not read in full.
- [Microsoft Azure SRE Agent](https://techcommunity.microsoft.com/blog/appsonazureblog/context-engineering-lessons-from-building-azure-sre-agent/4481200/):
  primary page again yielded no readable article; prior secondary account is not
  independent verification. Revisit when primary text becomes available.

The runner does not measure actual billed requests/tokens or guarantee which model
Copilot selected. No live Copilot results have been collected in this patch.
