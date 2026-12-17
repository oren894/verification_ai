# verification_ai

A team of AI agents that builds a UVM verification environment from a
specification, run by a manager program. A verification engineer brings the
spec (architecture document, sometimes a MAS); the team writes the Attribute
List, the Verification Plan, and the environment, then runs it, debugs it and
closes coverage. Humans sign off the AL and the VP and answer the questions
the spec leaves open.

This repository holds only the team: prompts, rules and the manager. Specs and
the generated environment live in each project's own repository.

## The team

| Stage | Author (only it edits its files) | Reviewers (send notes) | Inputs |
| --- | --- | --- | --- |
| AL | `al_author` | `al_reviewer_1` + `al_reviewer_2`, who merge their notes and agree before sending | spec |
| VP | `vp_author` | `vp_reviewer` | spec, AL |
| Environment frame | `environment_author` (`skeleton`) | `environment_guide` | VP |
| Agents | `uvm_agents_author` (only what the IPs do not provide) | – | VP, IPs |
| Reference model + scoreboards | `refmodel_author` | `refmodel_reviewer` | VP, spec |
| Stimulus + tests | `sequences_author` | `sequences_reviewer` | VP |
| Coverage | `coverage_author` (every AL ID) | `coverage_reviewer` | AL, VP |
| Assertions | `sva_author` | `sva_reviewer` | VP, spec |
| Integration | `environment_author` (`integrate`) | `environment_guide` | VP |
| Debug | `debug_runner` (owns only `reports/`) | – | everything |
| Coverage closure | `debug_runner` → `sequences_author` / `coverage_author` | – | coverage report |

The VP author also gets the AL: the VP must trace every AL ID to stimulus,
checker, coverage and test, and its reviewer checks that ID by ID.

## How the manager works

`manager/vmanager.py` is plain Python 3 (standard library only). It runs each
agent as a headless Claude Code session (`claude -p`) with:

- the role's prompt (`agents/*.md`) plus the active rules (`shared/rules/`);
- read access to the spec, the documents its role needs, the reference
  environments and the IPs; write access only where the role owns files;
- a JSON schema for its answer (`manager/schemas.py`): summary, files written,
  answers to notes, change requests, spec questions, rule-change proposals.

What it enforces in code, not just in prompts:

- **Ownership** — a snapshot before every agent run; any change outside the
  agent's files is reverted and reported back to it. To change someone else's
  file an agent sends a change request, which the manager routes to the owner.
- **Review loops** — reviewers note, the author fixes and answers every note by
  id, reviewers check again, until all approve. The two AL reviewers merge and
  confirm one list before the author sees it; disagreement they cannot settle
  is passed to the author marked as disputed. After `max_rounds` the loop
  escalates to a human.
- **Spec questions** — collected in `docs/spec_questions.md`; a blocking one
  pauses the run until you answer; answers go to `docs/spec_answers.md`, which
  every agent reads as binding.
- **Gates** — after the AL and the VP the run waits for your approval.
- **Tools** — agents can run only `manager/vai_sim.py` to compile and simulate;
  it launches through the `eda` rule (by default the lab's `qrun` wrapper).
- **State** — everything is in `.vai/state.json`; `run` resumes where it stopped.
  Every agent run is logged in `.vai/logs/`.

## Rules — checked, asked, changeable

Every rule is a named entry in the project's `vai.json` (`rules`), with its
text in `shared/rules/<id>.md` (or a project copy) and its settings:

| Rule | What it controls |
| --- | --- |
| `inputs`, `spec_questions`, `traceability`, `answer` | what agents treat as truth, how they ask, trace and answer |
| `ownership` | who may change which file (also enforced by the manager) |
| `eda` | how tools run: `launcher` = `qrun` / `direct` / `custom`, wrapper path, cpus, mem, parallel jobs, flags, coverage commands |
| `conventions` | the coding conventions file and the reference environments |
| `review`, `gates`, `loops`, `budget`, `agents_runtime` | rounds, sign-offs, iteration limits, spend limits, model |

- **Checked and asked**: `run` lists the rules and asks you to confirm them
  before the first agent starts, and again whenever any rule text or setting
  has changed since you confirmed.
- **Changeable**: `vmanager.py rules set eda launcher=direct`,
  `rules disable gates`, `rules edit spec_questions` (copies the text into the
  project so you can rewrite it). Then `rules confirm`.
- **Agents propose, humans decide**: an agent that finds a rule in its way
  returns a `rule_change_request`; the run pauses until you apply or reject it
  (`vmanager.py rule-change RC1 applied|rejected "note"`).

## Progress web page — every project gets one

- **`vai_dashboard.html`** in the project root is rewritten by the manager on
  every state change and refreshes itself in the browser: stage progress,
  spend, what waits for you (with the command to run), the AL and the VP
  rendered as tables, every review round (each note with the author's answer),
  spec questions, decisions and the log of agent runs. Nothing to start: open
  the file.
- **Interactive dashboard**: `vmanager.py web` (or `run --web`) serves the same
  views on `http://127.0.0.1:8765/` and adds forms to act: approve or reject
  the AL/VP with comments, answer questions, resolve escalations, decide rule
  changes, confirm rules. It binds to localhost; open it in your VNC session or
  through an SSH tunnel.
- Both are the `dashboard` rule (`static_file`, `refresh_s`, `host`, `port`,
  `serve_during_run`).

## Use

```sh
# once per project (in the project's repo)
python3 /path/to/verification_ai/manager/vmanager.py init . --block ctrl \
    --author "Your Name" --company Enics \
    --specs "specs/*.md" "specs/*.svg" \
    --reference-envs /path/to/rx-uvm-env/UVM_Training /path/to/previous_env \
    --ips dv_agent

python3 .../vmanager.py rules list        # review the rules, change what you need
python3 .../vmanager.py rules confirm
python3 .../vmanager.py run               # runs until done or something needs you
python3 .../vmanager.py status            # what is done, what waits for you
python3 .../vmanager.py approve al        # or: reject al "comments"
python3 .../vmanager.py answer Q3 "..."   # answer a spec question
python3 .../vmanager.py resolve E2 "..."  # decide an escalation
python3 .../vmanager.py run               # continue
```

Run it where the agents may use the grid (e.g. in your `qrun -i` session).
Agents run one at a time. It needs the `claude` CLI signed in; set the model
with `rules set agents_runtime model=opus` (per role:
`models={"al_reviewer_2":"sonnet"}`).

## Layout

```
manager/    vmanager.py (CLI), pipeline.py (flow), runner.py (one agent run),
            ownership.py, state.py, config.py (project + rules), schemas.py,
            vai_sim.py (compile/simulate helper), web.py (progress page and
            dashboard), roles.json (who owns what)
agents/     one prompt per role
shared/     rules/ (rule texts), conventions.md
templates/  vai.example.json
```
