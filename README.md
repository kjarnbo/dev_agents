# dev_agents

A GitHub Copilot (VS Code, Copilot harness) agent workflow: strategizer → planner → coder → reviewer, with iterative
approval of the brief and the plan, a read-only `ask` agent, rule capture, and scripts that enforce what prose cannot.
How to *use* it is in [`.github/harness/README.md`](.github/harness/README.md). This file is about *installing* it.

## Install into another repository
```
git clone <this repo> dev_agents
python dev_agents/install.py install /path/to/your/repo --dry-run   # see what would happen
python dev_agents/install.py install /path/to/your/repo
```
Then, in your repo: fill in the `TODO` markers in the seeded `AGENTS.md` (an existing `AGENTS.md` is never touched;
a snippet to add is printed), set the VS Code Session Target to **Copilot**, and commit `.github/` and `AGENTS.md`.

What lands in your repo: `.github/agents/*.agent.md`, `.github/hooks/`, `.github/harness/{scripts,templates,catalog,README.md}`,
`.github/cache/.gitignore`, and a record `.github/harness/.installed.json`. Tests, `evals/`, `CONTROLS.md`, `DECISIONS.md`, CI and
this installer are maintenance artifacts and stay here. Python 3 (stdlib only) must be available where VS Code runs.

Existing files are never overwritten: a file with the same name that the harness did not install is reported as a
**collision** and left alone. Nothing is written to `docs/`, plans or rules until you use the agents.

## Update
```
cd dev_agents && git pull
python install.py status /path/to/your/repo     # drift report, writes nothing
python install.py update /path/to/your/repo
```
| State | Meaning | Action |
|---|---|---|
| update | upstream changed, your copy untouched | overwritten |
| local-changes | you edited it, upstream did not change | kept |
| conflict | both changed | yours kept, upstream saved as `<file>.upstream`; resolve by hand |
| collision | a file you own already has that path | left alone, reported |
| remove / orphan-modified | removed upstream | deleted if untouched, kept if you edited it |

## Customize without forking
Do not edit upstream-owned files in your repo. Use the overlays described in the harness README:
`docs/rules/`, `docs/rules/agent-<name>.md`, `.github/harness/gates.json`, `.github/harness/config.json`.

## Develop the harness itself
Harness payload and tests live under `.github/`; behavioural evaluations live in `evals/`. Before committing:
```
python .github/harness/scripts/harness_lint.py
python -m unittest discover -s .github/harness/tests -v
```
See [`AGENTS.md`](AGENTS.md) for the map and rules, and `.github/harness/{CONTROLS,DECISIONS}.md` for why things are the way they are.

## Teach it your domain
Project discovery is driven by a data catalog (`.github/harness/catalog/signatures.json`, about 60 entries across
automotive, safety, security, embedded, web, infrastructure, build and test tooling). Add your own in
`.github/harness/signatures.local.json` in the target repo; it is project-owned and survives updates. To grow the shared
catalog, add entries here. Each needs `anchors`, regexes and a `sample` that must match (plus `negatives` that must not).
Check with `python .github/harness/scripts/profile_scan.py validate-catalog`.

## Evaluate agent behaviour

Use [the manual behavioural evaluation suite](evals/README.md) to compare ordinary Copilot against the harness,
or isolate a workflow change. It uses disposable fixtures, independent checks and resumable run records; no paid
model API is needed. These are measurements of actual agent behaviour, separate from the unittest suite.

## Not covered (alternatives I have not evaluated)
VS Code also supports user-level agent locations and agent plugins as distribution mechanisms. A user-level install
would still need the scripts in each repo, so copy-and-track was chosen. Revisit if plugins can ship scripts and hooks.
