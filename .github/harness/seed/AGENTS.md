# AGENTS.md — map for agents working in this repo

This file is a map. Keep it under 100 lines and link to detail instead of copying it here.

## This project
TODO: two sentences on what this repo is and how it is built.

## Commands
TODO: build, test and lint commands. Commit `.github/harness/gates.json` to have `verify.py` run them
in order (`[{"name": "build", "command": "..."}]`, fastest first). Without it, the `standards-discoverer`
finds and verifies them for you.

## Rules
Project conventions live in `docs/rules/`, one file per topic. Index:
- (none yet) Add one line here per file in `docs/rules/`.

## Project profile
`docs/rules/project-profile.md` records what kind of project this is (frameworks, standards, structure, naming).
Run the `standards-discoverer` agent to create it, review it, and commit it. Agents consult relevant parts; drafts are pointers, not rules.

## Working with the agent harness
- Workflow: `strategizer` → `planner` → `coder` → `reviewer`. You switch agents; each prints a `Next:` line.
- Each of the first two drafts an artifact and iterates with you until you say "approve".
- `ask` answers questions about the code and changes nothing.
- State lives in `docs/exec-plans/active/<date>-<slug>/`. `python .github/harness/scripts/phase.py status`
  shows where each plan is and which agent to pick next.
- Details: `.github/harness/README.md`.
- Agents, scripts and templates under `.github/` are upstream-owned: do not edit them here. Put project rules
  in `docs/rules/` (agent-specific rules in `docs/rules/agent-<name>.md`).
