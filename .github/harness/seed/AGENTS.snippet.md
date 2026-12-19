## Project profile
- `docs/rules/project-profile.md`: what kind of project this is. Run the `standards-discoverer` agent to create it.

## Working with the agent harness
- Workflow: `strategizer` → `planner` → `coder` → `reviewer`. You switch agents; each prints a `Next:` line.
- `ask` answers questions about the code and changes nothing.
- State lives in `docs/exec-plans/active/<date>-<slug>/`; `python .github/harness/scripts/phase.py status` shows where each plan is.
- Details: `.github/harness/README.md`. Project rules go in `docs/rules/` (agent-specific: `docs/rules/agent-<name>.md`).
- Agents, scripts and templates under `.github/` are upstream-owned: do not edit them in this repo.
