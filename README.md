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
| Spec (first) | `spec_analyst`: finds the holes, asks you guiding questions, writes our verification spec | `spec_reviewer` | source documents, your answers |
| AL | `al_author` | `al_reviewer_1` + `al_reviewer_2`, who merge their notes and agree before sending | spec |
| VP | `vp_author` | `vp_reviewer` | spec, AL |
| Environment frame | `environment_author` (`skeleton`) | `environment_guide` | VP |
| Agents | `uvm_agents_author` (only what the IPs do not provide) | – | VP, IPs |
| Reference model + scoreboards | `refmodel_author` | `refmodel_reviewer` | VP, spec |
| Stimulus + tests | `sequences_author` | `sequences_reviewer` | VP |
| Coverage | `coverage_author` (every AL ID) | `coverage_reviewer` | AL, VP |
| Assertions | `sva_author` | `sva_reviewer` | VP, spec |
| Integration | `environment_author` (`integrate`) | `environment_guide` | VP |
| Debug | `debug_runner` runs; `failure_analyst` finds whose bug each failure is | `failure_reviewer` (challenges every RTL-bug claim) | everything |
| Coverage closure | `debug_runner` → `sequences_author` / `coverage_author` | – | coverage report |
| Project site (after every stage) | `site_author` (owns `site/`) | – | spec, AL, VP, reports, manager facts |
| Every agent run | – | `supervisor` (read-only) checks it did nothing it may not | the run's claims, diff, sim journal |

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
  is passed to the author marked as disputed. From round 2 reviewers check
  their earlier notes and add a new note only if it is a blocker or major, or
  the fixes caused it, so the loop converges. After `max_rounds`, if only minor
  notes are left the author applies what is right and the stage ends;
  otherwise the loop escalates to a human.
- **Spec questions** — collected in `docs/spec_questions.md`; a blocking one
  pauses the run until you answer; answers go to `docs/spec_answers.md`, which
  every agent reads as binding. A question that any agent asks again (the same
  text, or nearly the same at the same place) is dropped, not put to you twice.
- **Gates** — after the AL and the VP the run waits for your approval.
- **Tools** — agents can run only `manager/vai_sim.py` to compile and simulate;
  it launches through the `eda` rule (by default the lab's `qrun` wrapper).
- **State** — everything is in `.vai/state.json`; `run` resumes where it stopped.
  Every agent run is logged in `.vai/logs/`.

## Our own spec — holes found, questions asked, then everything is built from it

Architecture documents are rarely closed. The first stage, `spec`, has the
`spec_analyst` read them and look for the holes, systematically per
interface, register, state machine and data path: undefined behaviour,
missing values, contradictions, ambiguous sentences, interface timing, reset,
errors, corner cases, concurrency. Each hole becomes a **guiding question**:
where it is, what is missing, why verification needs it, 2–4 concrete
options and the one it recommends. Critical and major questions stop the run
until you answer (`blocking_severities`); minor ones go ahead on the
recommendation.

Answer in the terminal (`answer Q3 2` = option 2, `answer Q3 ok` = the
recommendation, or free text) or on the dashboard (the options as choices,
the recommendation preselected, plus a box for detail).

How the questions converge:

- **One sweep.** Round 1 reads the documents once and returns every gap
  (up to `max_gaps`, most severe first). You get them in batches of
  `max_questions_per_round`; the next batch comes from the manager's queue,
  with no agent call.
- **Follow-ups only.** Later rounds fold your answers into
  `docs/spec/<b>_verification_spec.md` and return only gaps your answers
  opened. A round with nothing blocking ends the questions. The manager drops
  a question asked before.
- **A cap that asks nothing more.** After `max_rounds` question rounds, the
  last questions are still put to you; then one round applies the answers and
  asks nothing. What is left goes into the spec's open items with the
  analyst's recommendation.

Every statement in the spec carries its
source: `[src: MAS 4.2]`, `[ans: Q7]` or `[assumed: Q9, open]`. The
`spec_reviewer` checks nothing was invented or lost and every answer was
applied; you sign it off at the `spec` gate. From then on every agent gets it
as the binding spec, with the source documents as background.
`vmanager.py status` lists open questions with their options. Rule
`spec_analysis` (`max_rounds`, `max_questions_per_round`, `max_gaps`,
`blocking_severities`); off = start from the AL as before.

### Autonomy: the team asks you only at the sign-offs

Rule `autonomy` (on by default). Between sign-offs the team does not stop for:

- **questions** from any agent: the agent's own assumption is the answer for
  now (recorded, marked in the artifact); change it any time and what depends
  on it is redone;
- **rule change requests**: kept for you, the team goes on with the current
  rules ("Decided without you" on Progress; `status`);
- **a review that does not converge**: one last fix round, then the stage goes
  on with the open notes recorded;
- **analyst/reviewer disputes** on a failure: the reviewer's verdict stands;
- **a failed agent run**: retried `agent_retries` times (1) first.
- **questions already waiting for you** when autonomy is on: answered the
  same way at the next `run`.

Each is listed as "decided without you" on the next sign-off card; approving
the gate accepts them. The run still stops at the sign-offs (spec, AL, VP),
for the supervisor, when the infrastructure is down, when debug iterations
run out, and for a change no role may make. `rules disable autonomy` brings
back the stop-on-everything behaviour.

### Questions in plain words — the question_writer

Agents write questions for themselves: short, full of section numbers and
jargon. Before any question reaches you, the `question_writer` agent reads the
spec around it and rewrites it so it can be answered without opening the
spec:

- a short **title** and the question **in plain words**;
- **background**: what this part of the block does, the signals involved, and
  exactly what the spec leaves open;
- the **spec quote** it is about (both places when they disagree);
- a concrete **example** with values and cycles;
- **why it matters** for verification;
- **each option** with what the design would do and what we would check (the
  options keep their order and meaning; a question without options gets 2–4);
- the **recommendation** with its reason and source;
- the **terms** used, and a note if the spec seems to answer it after all.

The agent's original question stays under it (dashboard: "Original question";
`docs/spec_questions.md`, which the manager now rewrites from the state).
`status` prints the plain version. The writer explains, never answers; if it
fails, the question is shown as asked and the run goes on. Rule
`question_writer`: `language` (default English; e.g. `rules set
question_writer language=Hebrew`, names stay as in the spec),
`include_self_answered` (also explain the answers agents gave themselves),
`batch_size`.

The question writer also explains **rule change requests** (what would change,
what yes and no mean, and what "yes" takes: a one-click button when it is one
setting, `rule-change RCn apply`; otherwise who must change what) and
**escalations** (the decision needed, with ready-made options:
`resolve En 2`). Items raised before it existed: `vmanager.py explain`, or the
"Explain this in plain words" button on the card. Empty forms are not sent:
the card says what is missing.

### Document pages (VP, AL, spec)

The dashboard shows the VP, the AL and the spec as engineering documents: a
cover (title, project, source specs, date), the plan at a glance (tests,
coverage rows, AL IDs, files to build, spec decisions, pending), dark-blue
section bars, blue sub-headings, blue-header tables, amber boxes for pending
assumptions. AL IDs and question numbers are marked; hovering a Qn shows the
question and its answer. Contents follow the scroll; "Print / PDF" gives a
printable document with the cover on its own page; "Download .md" the source.

### Run space cleaner

`vmanager.py clean [--dry-run]`, and automatically after every regression (the
`cleanup` rule). A program, not an agent: inside `runspace/` only, it removes
the simulator library of every finished run (the bulk of the space), passing
logs beyond the newest 2 per test, failing logs older than 7 days, old reports,
waveforms older than 2 days and simulator scratch. It never removes a log a bug
or a failure points at, anything younger than 30 minutes, the newest build,
the run-job files or the coverage database (unless `coverage_keep_days` is
set), and never follows links. The Agent runs page shows the run space's
size with a "Clean now" button.

### Real-life scenarios first

The VP lists how the block is really used (configuration as software does it,
typical programs or traffic, real load, errors and recovery, long runs), and
that is the base of the stimulus: at least 60% of the tests and runs are
scenario tests; directed corner tests are a second layer and must say why
real use does not reach their corner; coverage holes are closed through the
scenarios first. vp_author, vp_reviewer, sequences_author and
sequences_reviewer carry this.

### A site for everyone

The dashboard is written for people who are not verification engineers too:
one readable font and bigger text everywhere; an "In plain words" card on
Progress (done / now / next / what we need from you); step names in plain
words with a hover explanation; a **Questions** page in three groups
(waiting for you, the team decided — keep or change it, answered); a **Help &
words** page (how it works in a minute, the steps, a glossary); jargon in the
documents underlined with its meaning on hover. The attribute list is one plain
table laid out like the team's Excel AL (a row per group, each rule's cells
merged down over its coverage rows), drawn calmly: light grid, long text on
the left, priority and Implemented / Checked as small soft tags. Keeping the team's
answer to a question reopens nothing.

### Architecture diagrams

The VP's architecture is a block diagram (`manager/diagram_blocks.py`): groups
of boxes, each box with a title and 1–4 lines on what it does, arrows at right
angles coloured by kind (stimulus, output, scoreboard, model, streams dashed),
a legend of box colours and arrow kinds. The reference model sits under the
DUT (`group Model [model] under <DUT>:`). The older one-line-per-row format is
still drawn.

The VP's architecture is a ```` ```diagram ```` block (rows, nodes with a
kind, labelled arrows; format in `manager/diagram.py`) that the dashboard
draws as a picture: layers, coloured boxes per kind, arrows with port names, a
legend. `python3 manager/diagram.py < block.txt > arch.svg` gives the SVG for
the site or slides.

### Self-answer mode (default)

Rule `spec_analysis.self_answer` (on by default): the spec analysis runs
alone. The spec_analyst answers every question itself, with the reason and
its source (the documents first, then the block's own patterns, then common
practice, then the checkable, less permissive choice). Every question and its
answer is written to `docs/spec_questions.md` and `docs/spec_answers.md`
("decided by spec_analyst, not yet confirmed by you"); nothing waits for you
except the spec sign-off gate. A follow-up round applies the answers and
answers whatever they opened, until a round finds nothing (at most
`max_rounds`). The spec_reviewer checks that each decision has a sound reason.

Every answered question becomes an attribute, so that when the DUT and the
reference model run, the scoreboard checks they do the same on it. The AL
author cites each Qn on an attribute row with an `(expected: …)` coverage
row (a remark elsewhere does not count); the VP gives each Qn its model
behaviour, scoreboard compare and test; the reference model implements it
with a `// Qn:` comment. The manager sends the AL, the VP and the model back
until every Qn is cited; `docs/spec_decisions_trace.md` (dashboard:
Decisions in the AL) shows each Qn with its AL attributes and VP / model
status. `vmanager.py answer Qn "…"` changes any answer:
the spec and the AL are reopened with the new answer as a note.
`rules set spec_analysis self_answer=false` brings the questions back to you.

## The AL — in the team's format and by its rules

The AL follows the team's AL practice (`agents/al_author.md`): one section per
group, attributes "The module shall …" that are checkable from outside, and
under each attribute **one coverage case per row** (the coverage rows are the
heart of the AL). The columns: ID · Attribute · Notes / Assumptions · Spec ref
· Attribute Priority · Coverage Priority · Implemented · Checked · Coverage
(always last). A coverage row below its attribute leaves the ID empty.

- SYS holds only global assumptions, with no priority, status or coverage;
  the manager does not count them as unimplemented.
- Coverage rows: a random baseline, boundaries (min, min+1, max−1, max) and
  both sides of every decision, configuration coverage, every unused input
  driven random and driven X, transitions, no "/"-combined cases, no ranges,
  `(expected: …)` only for what a checker can verify.
- Notes keep TBDs with their section, apart from "not defined", our own
  observations and "to confirm with the architect". ARCH over MAS.

The other authors follow the same idea: each prompt (`agents/*_author.md`)
holds concrete practice for its part (driver reset and X on unused inputs,
monitor from the pins only, explicit model arithmetic, scoreboards that fail
on zero compares, corner-weighted constraints, `disable iff` and covers
against vacuity, explicit bins) and ends with a self-review list; the
matching reviewer checks the same list.
- Priorities on both levels, the whole High / Medium / Low scale; a coverage
  row never above its attribute.

The AL reviewers check the same list; the spec analyst applies ARCH-over-MAS,
collects every TBD and asks for pages it was not given; the coverage author
turns each coverage row into a bin or a cross. Older ALs (one "Test cases"
cell, one "Priority") still parse.

## When a test fails: environment, RTL or spec?

The `debug_runner` runs the tests and groups the failures by their first
error. It does not decide whose bug it is. Every new failure goes to the
**`failure_analyst`**, which works black-box (it never sees the RTL):

1. Was the stimulus legal per the spec? If not, it is an **environment bug**:
   a change request to the sequence or agent author.
2. Does the expectation (reference model, checker) follow the spec? If not,
   it is an **environment bug** for the model or checker author.
3. Is the spec clear? If not, it is a **spec question** to you.
4. Only when all three hold and the DUT's ports contradict a cited statement
   is it an **RTL bug**. Infrastructure problems, and "needs more info" with
   exactly what to run next, are the other verdicts.

Every RTL-bug claim then goes to the **`failure_reviewer`**, a skeptic that
tries to find an environment or spec cause. Only a claim it cannot refute
becomes a bug, `B1`, `B2`, …, with a report for the designer in
`reports/bugs/B1.md`: expected vs observed, the spec statement, the AL IDs,
the failing runs, a reproduce command, why it is not the environment, and the
skeptic's check. If the two disagree twice on the same failure, it comes to
you with both positions.

- Later runs that fail the same way (numbers and times aside) are added to
  the bug without a new analysis. When every failure left is a known bug, the
  debug stage ends and the run goes on.
- The dashboard's **Bugs & spec decisions** page lists every failure group of
  the last debug run with its verdict and what it waits for, then the spec
  questions that must be answered before a failure can be called an RTL bug
  (answer them there), then the bugs. It is read from the run logs
  (`manager/triageview.py`).
- You decide on that page or in the CLI:

  ```bash
  python3 manager/vmanager.py bug                      # list
  python3 manager/vmanager.py bug B1 confirm           # real: goes to the designer
  python3 manager/vmanager.py bug B1 reject "why"      # not a bug: back to the analyst
  python3 manager/vmanager.py bug B1 fixed "rtl r123"  # the designer fixed it: retest
  ```

  After `fixed`, the next `run` reruns the bug's tests; it is closed when
  they pass. Your reason for a `reject` is binding for the analyst.
- The AL and the project site mark the attributes an open bug touches.
- Rule `dut_bugs`: `challenge` (the skeptic, default on), `pause_on_new`
  (stop the run at each new suspected bug, default off), `max_disputes`.

## The RTL is a black box

`rtl/` (rule `rtl_blind.paths`) is hidden from every agent: the `claude`
permissions deny Read, Grep, Glob, Edit, Write and any shell command that
names it, and shell commands that print file contents (`diff`, `git diff`,
`git log`) are not allowed while it is on. `vai_sim` still compiles it
through `rtl_filelist`; RTL source lines that the tools echo in logs are
replaced by `[RTL source line hidden]` (message, file and line number stay),
and the full logs are kept in `.vai/hidden/logs/` for you. The supervisor
flags every attempt to see it (from `claude`'s `permission_denials`) and any
added line identical to an RTL line (blocker). Agents are told to verify from
the spec only and to ask when the spec does not name what they need.

## Project site — spec, AL, VP and coverage per AL ID

After every stage the `site_author` agent builds `site/` (open
`site/index.html` from disk, or `/site/` on the dashboard): overview, the spec
with each section linked to its AL IDs, the AL with filters and a badge per
ID for **Implemented** and **Checked**, the VP with its traceability matrix,
a coverage page per AL ID, and the questions.

The agent writes the pages; it never decides a status. The manager computes
every status (`manager/sitefacts.py`) and writes it to `site/data/facts.js`
on every state change, which the pages render in the browser. It also writes
`site/data/vai-theme.css`, the dashboard's design (`manager/theme.py`); the
site author builds every page with it, and the manager reports any page that
does not link it, so the site, the dashboard and the agents page look alike.

Statuses:

- **Implemented**: from the `// AL: GRP-NN` tags in `sv/`, by where they sit
  (coverage, assertion, scoreboard/model, stimulus, test). `partial` = code
  names the ID but no coverpoint does.
- **Checked**: from the debug runner's per-ID result of the last coverage run
  (`al_coverage`: hit / partial / missed / no coverage), `waived` when the
  VP waives it, `not run` before any coverage run.

After the agent runs, the manager checks the site (every AL ID shown, no
remote resources) and sends it back once with what is missing. Rule `site`
(`after`, `max_fix_attempts`); `vmanager.py site` rebuilds it now,
`site --facts-only` refreshes only the data.

## Agents view — who works now, who talks to whom

`site/agents.html` (in the project site, updates itself in place every 5 s) and the
dashboard's Agents page draw the team as a diagram: one box per agent, plus
you, the manager and the supervisor, coloured by status (running, waiting,
blocked, failed, done, idle; "needs you" on your box). Arrows are the
messages between them: review notes, the two AL reviewers' merge and confirm,
the author's answers, hand-offs between stages, change requests and their
answers, spec questions and your answers, escalations and decisions,
supervisor findings, coverage holes. An arrow's thickness is the number of
messages and the latest ones move; hover for the last message, click an agent
to see only its traffic. Below it, the message feed.

The manager draws it from its own state (`state.json`: `active`,
`last_runs`, `events`), never an agent, so it is live and exact
(`manager/agents_view.py`).

## Run conditions — set once, enforced every run

When you start a project (`init`), the manager asks the run conditions: how
jobs launch (launcher, qrun path, queue, cpus, mem, jobs in parallel) and what
agents may run (commands, test patterns, jobs per call, seeds per test, jobs
per day, coverage runs, hours). You confirm them with the rules. `vai_sim`
checks every call against them and refuses, with the reasons, anything
outside; the agent then proposes a `run_limits` change for you to decide. No
question per run.

Change them any time with `vmanager.py limits --ask` or
`rules set run_limits key=value`; the next `run` shows only what changed and
asks you to confirm that.

## Checked per AL ID — from the imc report, by the manager

At each closure iteration the manager reads the imc coverage report itself
(`manager/imc_report.py`): it finds which covergroup / coverpoint / cross
carries each `// AL:` tag and takes its percentage from the report: `hit`,
`partial`, `missed`, `not in report` (tagged but absent: wrong name or not
compiled), `no coverage`. It uses only a report `vai_sim` produced: the
report's sha256 is in the sim journal, and a changed file is refused. The
debug runner's own per-ID view is kept only as a fallback and where it
disagrees the report wins. At the end, the AL author writes the manager's
Implemented / Checked values into the AL; the manager checks the file and
escalates if it still differs after a second try.

### Coverage page

The dashboard's **Coverage** page (`/coverage`, also in the static dashboard)
shows the functional coverage against the goal, the rules fully covered
(overall and per group), and what is not covered: every rule that never
happened, is not measured, is missing from the report or is only partly
covered, most important first, each with the exact cases (bins) that are
missing and their comment from the code. It reads the newest genuine imc
report, and so do the Implemented / Checked columns of the attribute list page
(with the missing cases per rule and "show only the ones not fully covered").
The static dashboard is rewritten after each `coverage` call and on `submit`.
The Coverage page is right as soon as `vai_sim.py coverage` made one. Page:
`manager/covview.py`.

### Merging coverage (`vai_sim.py coverage`)

- A tool that is not in PATH is set with its full path in the `eda` rule
  (`imc`, `simulator`); it is launched by its bare name with its folder first
  in PATH, because `qrun` refuses a job name with a `/`. For ENICS:

  ```bash
  python3 manager/vmanager.py --project DIR rules set eda imc=/tools/cadence/VMANAGER/25.09.003/tools/bin/imc coverage_tcl_verified=true
  ```

- Runs are merged per build configuration (the `+define+` / `-defparam` options
  of their call, from the sim journal). The default configuration is the
  project's coverage; each other one gets its own report.
- The debug runner runs `coverage` after each full regression. If it fails or
  is skipped, the reason (qrun's or imc's own words) is in the journal, the
  debug report, `status` and the dashboard; in the closure stage it stops the
  run as an escalation.

## Supervisor — nobody does what it may not

Ownership (revert) and tool limits are enforced in code. After every agent run
the supervisor checks what those cannot (`manager/supervisor.py`):

- **claims against facts**: `compiled: pass`, `status: clean`, a coverage
  percent — checked against `.vai/sim_calls.jsonl`, the journal `vai_sim.py`
  writes on every call (agents cannot write `.vai/`); files claimed but not
  changed;
- **faking green** in the lines the agent added: `$assertoff`, severity
  overrides, `UVM_NO_ACTION`, new `ignore_bins`, coverage weight/goal changes,
  the pass banner, `disable iff (1)` (rule `supervisor.red_flags`, with
  per-role `allow`); `AL:` tags removed; AL Implemented/Checked edited by
  hand; repeated ownership violations.

When a check fires, the read-only `supervisor` agent reads the diff and
confirms or dismisses each finding and can add its own
(`agent_review`: `flagged` / `always` / `never`). Confirmed findings at
`escalate_severity` (default blocker) stop the run as an escalation; your
`resolve` decision goes to the author. Everything is listed by
`vmanager.py supervision` and on the dashboard's Supervisor page.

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
| `spec_analysis` | the first stage: rounds, questions per round, which severities wait for you |
| `rtl_blind` | folders no agent may see; log redaction; copy check |
| `run_limits` | what agents may run: commands, tests, jobs, seeds, cpus/mem caps, hours |
| `site`, `supervisor` | when the project site is rebuilt; supervisor checks, red flags, when to stop |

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
- **Link for the VPN — `vmanager.py web --share`**: serves the dashboard (and
  the project site under `/site/`) on the machine's network address and prints
  the link, e.g. `http://<lab-machine>:8765/`. It opens only from the internal
  network, so on a laptop only while connected to the VPN, and asks for a
  password:
  - clients outside `allowed_networks` (default: the private ranges 10/8,
    172.16/12, 192.168/16) get 403, so even if the port were exposed, it would
    not answer the internet;
  - every page needs a sign-in; set the password once with
    `vmanager.py web-password` (only a salted hash is kept, in
    `~/.vai_web_password`, mode 600). Without one, `--share` refuses to start
    (or asks for it on a terminal). Sessions last `session_hours`; after
    `max_failed_logins` wrong passwords an address waits `lockout_minutes`;
  - any address other than localhost gets the same protection, `--share` or not;
  - plain http by default: the VPN encrypts the way in, but traffic inside the
    lab network is not. Give `tls_cert` / `tls_key` for https;
  - `rules set dashboard share=true` shares it on every `run --web` too;
    `allowed_networks` can narrow it to the VPN pool only.
- One design for all of them (`manager/theme.py`): a dark sidebar with the
  sections and how many things wait for you, a header banner, stat cards, the
  stage pipeline as a stepper, status chips, AL IDs and source tags as badges,
  tables with a sticky header and a row filter, documents with a contents
  column, and questions with their options as choices.
- **Live without reloading**: every page updates itself in place (the
  dashboard every 5 s, the static page every `refresh_s` up to 10 s, from
  `.vai/dashboard_live.js`): only the content is swapped, and only when it
  changed, so there is no white flash, the scroll position, open sections and
  the selected agent stay, and nothing updates while you type an answer.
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
python3 .../vmanager.py run               # continue (or: submit --wait once, see Auto-continue)
python3 .../vmanager.py site              # rebuild the project site now
python3 .../vmanager.py supervision       # what the supervisor found
python3 .../vmanager.py limits [--ask]    # show / change the run conditions
```

Run it where the agents may use the grid (e.g. in your `qrun -i` session).
Agents run one at a time. It needs the `claude` CLI signed in; set the model
with `rules set agents_runtime model=opus` (per role:
`models={"al_reviewer_2":"sonnet"}`).

## Auto-continue — the run goes on by itself after you act

Without it, `run` exits with code 3 when it pauses, and someone must start it
again after every sign-off. With it, one grid job runs the whole pipeline and
waits for you in between:

```sh
python3 .../vmanager.py submit --wait            # queue `run --wait` as a grid job
python3 .../vmanager.py submit --wait --mem 12G  # mem_free of the job (default: rule)
python3 .../vmanager.py run --wait [--until vp]  # the same, in this shell / job
```

`submit` runs, in the project directory:
`qsub -cwd -V -N vai-run -l mem_free=8G -o runspace/vai_run_job.out -j y runspace/vai_run_job.sh`
(the job script is written to `runspace/` and runs `vmanager.py --project <dir> run --wait`)
and prints the job id.

- **Waiting**: on a pause `run --wait` does not exit. It prints what it waits
  for, then sleeps and checks `.vai/state.json` every `continue.poll_seconds`
  (default 120 s). It looks at the file's mtime first and parses it only when it
  changed. No agent and no `claude` process runs while it waits.
- **Resuming**: it goes on when everything it was waiting for is settled: the
  gate approved or rejected, the question answered, the escalation resolved,
  the bug confirmed, rejected or marked fixed, the rule change applied or
  rejected, the rules confirmed. Any other change does not resume it. If you
  settle the item in the moment before the wait starts, it goes on at once.
- **Gates are unchanged**: nothing moves past a gate without you. Auto-continue
  only removes the resubmission.
- **Exit codes**: 0 when every stage is done or `--until` is reached; 4 after
  `continue.max_wait_hours` (default 48) with no change at all in the state, so
  a forgotten job frees its slot; 5 when another runner holds the lock; the old
  codes otherwise (2 rules not confirmed in a plain run, 1 on an error). Why it
  exited goes to the job log and to `.vai/runner.log`.
- **Usage limit**: if an agent run fails on the account's usage limit, it
  waits until the reset time in the message (+1 min), or backs off 5, 10, 20,
  40 min, then 1 h, and retries the same step. The stage does not fail. Past
  `max_wait_hours` of such waiting it exits with code 4.
- **One runner per project**: `.vai/runner.lock` holds the JOB_ID, host, pid,
  start time and what the runner does now. `run` (with or without `--wait`)
  and `submit` refuse while the holder is alive: the pid when the lock is on
  this host, else `qstat -j JOB_ID`. A dead holder's lock is taken over with a
  warning. `submit` reserves the lock for the job it queued, so a second
  submit is refused; the job takes its own lock when it starts. qdel (SIGTERM)
  releases the lock; a killed job's lock is found dead and taken over.
- **Dashboard**: the Progress page and the agents view show the runner:
  running (which agent, since when), waiting (for what, since when), queued, or
  none, with job id and host. With no live runner, the Progress page offers
  **Start run**, which calls `submit --wait`; after Approve / Answer / Resolve
  it says that no runner is waiting to go on. Nothing is ever started
  without you pressing it. `status` prints the runner too.
- Rule `continue`: `enabled`, `poll_seconds`, `max_wait_hours`, `submit_mem`.
  Off: `--wait` runs like a plain run.

Tests: `python3 -m unittest discover -s tests -v` (fake `claude`, `qsub` and
`qstat`; no grid or account needed).

## Layout

```
manager/    vmanager.py (CLI), pipeline.py (flow), runner.py (one agent run),
            ownership.py, state.py, config.py (project + rules), schemas.py,
            sitefacts.py (status per AL ID for the site), supervisor.py,
            imc_report.py (Checked per AL ID from the imc report),
            covview.py (the Coverage page),
            agents_view.py (live diagram of the agents and their messages),
            vai_sim.py (compile/simulate helper), web.py (progress page and
            dashboard), autocontinue.py (run --wait), runlock.py (one runner
            per project), roles.json (who owns what)
tests/      test_continue.py, fake_claude.py
agents/     one prompt per role
shared/     rules/ (rule texts), conventions.md
templates/  vai.example.json
```
