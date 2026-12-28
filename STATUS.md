# Status and handoff

Where the project stands, for whoever continues it (human or a new Claude
session, which has none of the history that built it).

## Goal (from the owner)

Full autonomy in verification: a verification engineer gives only the
architecture document (sometimes a MAS); a team of agents run by a manager
writes the AL, the VP and the UVM environment, runs it, debugs it and closes
coverage. Requirements the owner set:

- Roles and inputs: AL author (spec only); **two** AL reviewers who review,
  discuss together and send one agreed list, looping until all agree (only the
  AL gets two); VP author (spec + AL) and VP reviewer; coverage author (AL + VP,
  every AL ID into coverage); reference-model author + reviewer; UVM agents
  author (only agents not already in the IPs); sequences author + reviewer;
  environment author + environment guide (guide only gives notes).
- **Only the agent that made a file may change it**; others send notes or
  change requests.
- The environment follows the owner's previous environments
  (`rx-uvm-env/UVM_Training`, the CTRL environment): see `shared/conventions.md`.
- **Rules are checked, asked and changeable**: nothing is hard-coded policy;
  e.g. the lab `qrun` wrapper is the default `eda.launcher`, not a fixed rule.
- **Every project gets a progress web page** (AL, VP, reviews, progress) and a
  dashboard where the human reviews and decides.
- Added on the owner's agreement: run/debug agent, SVA author + reviewer,
  coverage reviewer, spec-question channel, deadlock limits with escalation,
  human gates on AL and VP, compile gate before hand-off, coverage-closure loop.

## Design decisions

- Manager = plain Python 3.9 stdlib (`manager/`), running each agent as a
  headless `claude -p` with `--json-schema`, `--tools`, `--allowedTools`,
  `--append-system-prompt`, `--settings` deny rules. Chosen because the lab
  machine has Python 3.9 and no pip/Node/Agent SDK, and the agents must run
  where the EDA grid and the specs are. Hosted agents cannot reach them.
- Ownership is enforced by snapshot/revert around every agent run
  (`ownership.py`), not trusted to prompts.
- Agents get no direct EDA access: only `manager/vai_sim.py`, which launches
  through the `eda` rule (`qrun` batch + `qstat` polling, `direct`, or a
  custom template). `qrun -i` needs a pty and does not work from a headless
  agent; batch `qrun` with `xrun -l <absolute NFS path>` does.
- The static page `vai_dashboard.html` is rewritten on every state save; the
  interactive dashboard is `vmanager.py web`.

## Tested (on a dummy 8-bit counter spec, model haiku)

- `init`, `rules list/show/set/confirm`; a rule change forces re-confirmation;
  `run` refuses until confirmed.
- AL stage end to end: author, two independent reviews, merge, confirm, author
  fixes with per-note answers; escalation after the round limit; `resolve`
  feeds the decision back to the author and restarts the review rounds;
  agent change requests routed (bug found and fixed: requests aimed at
  manager-kept docs are now recorded instead of escalated).

## Added: project site agent and supervisor

- `site_author` builds `site/` after every stage; statuses come only from the
  manager (`sitefacts.py` → `site/data/facts.js`). `debug_runner` now returns
  `al_coverage` (per-ID result) in the coverage task.
- `supervisor` checks every agent run (claims vs the vai_sim journal, red
  flags in the diff, AL status edits, tag removal) and stops the run on
  confirmed blockers.
- Tested with a stub `claude`: AL stage + site build; a coverage author that
  claims `compiled: pass` without compiling and adds `$assertoff` is stopped
  (E1), a false "files written" claim is dismissed by the supervisor; resolve
  forwards the decision to the author; dashboard `/site/` and `/supervision`.
- Not tested with real models: the quality of the pages the site agent
  writes, and the supervisor agent's judgement.

## Added: imc report parser and run conditions

- `imc_report.py`: Checked per AL ID computed by the manager from the imc
  report (tag → covergroup/coverpoint → percentage); only reports whose hash
  vai_sim journaled. Tested on two synthetic layouts (indented table, pipe
  table), duplicate coverpoint names across covergroups, and a tampered
  report. **Not tested on a real imc report**: the layout may need a tweak,
  and `report -detail -metrics covergroup -out {detail}` is unverified.
- Closure: the AL author writes the manager's V/X values; the manager checks
  the file and escalates after a second mismatch.
- `run_limits` rule: asked at `init` (or `limits --ask`), enforced by
  vai_sim (refusals journaled; the supervisor flags repeated attempts).
  Rule re-confirmation now shows only what changed.
- Agents' Bash timeout is raised to `eda.job_timeout_s` + 10 min through the
  `--settings` env (BASH_DEFAULT/MAX_TIMEOUT_MS) so a grid job does not cut
  the vai_sim call; check this on site.

## Added: agents view

- The manager records every message between agents (`state.events`), the
  running agent (`state.active`) and each role's last run; `agents_view.py`
  draws them as an SVG diagram + feed in `site/agents.html` (manager-written,
  agents may not edit it), the dashboard's /agents and vai_dashboard.html.
- Tested with the stub: AL review with two reviewers (handoff, notes, merge,
  confirm, answers, approve), questions and answers, gate, supervisor stop,
  escalation; screenshot checked. Some long arrows (to "You") cross boxes.

## Added: spec stage and hidden RTL

- Stage `spec` before the AL: `spec_analyst` (gap analysis → guiding
  questions with options and a recommendation → `docs/spec/<b>_verification_spec.md`
  with a source tag per statement), `spec_reviewer`, gate `spec`. Later agents
  get it as the binding spec. Projects already past the AL skip it.
  Tested with the stub: question pause, answer by option number, second round,
  review, gate, AL author's inputs; dashboard radio answer.
- `rtl_blind`: deny rules for the RTL folder(s) and the raw-log store; content-
  printing shell commands removed; logs redacted by vai_sim; supervisor
  checks `permission_denials` and copied RTL lines. **Checked with the real
  `claude` CLI** (haiku): Read, `ls rtl`, Glob denied; Grep from the root skips
  the folder; denials reported in the JSON.
- Not tested: the analyst's question quality on a real MAS; redaction on real
  xrun logs (the source-echo line before `*E,` is assumed).

## Added: dashboard redesign

- `manager/theme.py`: one design system for the dashboard, the static page and
  the project site (written to `site/data/vai-theme.css`; `site_author` must
  link it, `check_site` reports pages that do not). `web.py` presentation
  rewritten: sidebar with waiting counts, banner, stat cards, pipeline stepper,
  chips, tables with sticky header and filter, documents with contents,
  question options as radio choices, rule cards. The agents diagram and its
  status area are unchanged. Checked with screenshots (progress, spec, AL,
  reviews, rules, static page).

## Added: VPN-only link

- `vmanager.py web --share` (`manager/webauth.py`): binds the network address,
  answers only clients in `allowed_networks` (private ranges by default),
  password sign-in (PBKDF2 hash in `~/.vai_web_password`), HttpOnly SameSite
  session cookie, lockout after failed logins, safe `next` redirects, optional
  TLS, Sign out link. `vmanager.py web-password` sets the password.
  Tested here: refuses to start without a password; no cookie → login (pages,
  `/site/`) or 401 (actions); wrong / right password; logout; lockout (429);
  open-redirect attempt; a client outside the networks gets 403; local mode
  unchanged. Not tested: on the lab machine through the real VPN, and TLS.

## Fixed: spec questions did not converge

- Seen on a real run: four rounds with about the same number of questions,
  then a stop at the round limit. Cause: the analyst re-swept the documents
  every round, capped at 15 per round, so a big MAS never ran out. Also, the
  last round's questions were escalated before the engineer saw them.
- Now: one full sweep (`max_gaps`), batches released by the manager with no
  agent call, follow-up rounds only for gaps the answers opened, conservative
  duplicate drop, and at the cap a final `apply` round instead of an
  escalation. Projects stopped by the old limit recover on the next `run`:
  the escalation is withdrawn and the open questions are asked.
- Tested with a stub: 35 gaps → batches 15/15/5 → 1 follow-up with 2 → done
  (3 analyst calls); an analyst that never converges stops at the cap and
  applies; a stuck old-style project recovers.
- Same pattern fixed elsewhere: questions from any other agent are dropped
  when already asked (by anyone, answered or not); review rounds after the
  first only check earlier notes plus new blocker/major ones; at the review
  limit only-minor notes end the stage instead of escalating. Tested with a
  stub: a reviewer's repeated question dropped 3 times; minor notes at the
  limit → gate; a major note at the limit → escalation.

## Fixed: live pages without a white flash

- The agents page reloaded itself every 5 s, and the static page every 30 s,
  with a white flash and a jump to the top. Now every page swaps only its
  content in place when it changed (server pages fetch themselves; pages
  opened from disk load a manager-written data file). Paused while the user
  types or picks an option. Browser-tested: zero reloads, updates arrive,
  scroll, filter and typed text kept, on the dashboard, the static file and
  site/agents.html.

## Added: failure analysis and RTL bugs

- `failure_analyst` (black-box root cause: stimulus legal? expectation per
  spec? spec clear? only then RTL) and `failure_reviewer` (skeptic for every
  RTL-bug claim). Upheld claims become bugs B1.. with a designer-ready report
  in `reports/bugs/`; repeats are matched by first-error signature; when all
  failures are known bugs the debug stage ends; `bug` command and the RTL bugs
  page for confirm / reject / fixed (automatic retest, closed on pass);
  disputes twice → escalation; bugs on the AL attributes in the site facts.
  The `debug_runner` no longer classifies test failures itself.
- Tested with a stub: env bug → change request done; RTL bug → challenged,
  upheld, B1 with report; same failure with other numbers and seed → matched
  to B1 without analysis, stage done; confirm → fixed → retest → closed;
  skeptic disagrees twice → escalation, and the analyst sees the objection;
  reject needs a reason and reopens debugging. Not tested on a real failure.

## Added: the team's AL practice in the agents

- From the team's AL-writer guide: `al_author` (format, SYS rules, attribute
  and Notes rules, coverage-row rules, priorities, self-review checklist,
  re-scan after each note), `al_reviewer` (the same as review criteria),
  `spec_analyst` (ARCH over MAS, tables, naming differences, missing pages,
  TBD collection), `coverage_author` (coverage row → bin / cross / assertion).
- AL format: attribute priority and coverage priority, Coverage last, one
  coverage case per row (continuation rows with an empty ID); `parse_al`
  reads both the new and the old format; SYS assumptions are not counted.
  The dashboard groups coverage rows under their attribute. Tested: parse
  of both formats, facts, expected status, dashboard rendering, AL stage
  regression with the stub. Not tested: a real AL written by the agent.

## Added: specific practice for every author and reviewer

- The other authors got the same kind of concrete practice and self-review
  list as the AL author: `vp_author` (sections that each build agent can
  work from alone, every AL coverage row traced to a bin and a test, SYS →
  constraints, compare points, concrete numbers), `uvm_agents_author` (driver
  reset, idle and X on unused fields, bounded waits; monitor from the pins
  only; protocol checks), `refmodel_author` (timing level, explicit
  arithmetic, X handling, per-operation compare, scoreboards fail on zero
  compares), `environment_author` (pack, interfaces, top with timeout, config
  object, objections, pass/fail line, list order), `sequences_author` (one
  named constraint per rule, corner-weighted distributions, the sequence set,
  tests that print seed and knobs, hole closing within the spec),
  `sva_author` (`disable iff`, `|->`/`|=>`, bounded delays, covers against
  vacuity, X checks, assert vs assume) and `coverage_author` (sampling,
  explicit bins, crosses, options).
- The matching reviewers (`vp_reviewer`, `environment_guide`,
  `refmodel_reviewer`, `sequences_reviewer`, `coverage_reviewer`,
  `sva_reviewer`) check the same lists. Paths, ownership, tasks and schemas
  are unchanged. Tested: every role's prompt loads. Not tested on a real run.

## Added: spec analysis on its own, every answer checked in the AL

- `spec_analysis.self_answer` (default on): the spec_analyst answers its own
  questions (and the spec_reviewer's), all written to spec_questions.md and
  spec_answers.md; follow-up rounds until nothing new; no question waits.
- The AL author gets every answered question; the manager adds a major note
  per Qn the AL does not cite, until all are cited; trace file
  `docs/spec_decisions_trace.md` and a dashboard page. Reviewers check that
  the decisions are sound (spec) and applied right (AL).
- Every decision is an attribute: only a citation on an attribute row (or
  its coverage rows) counts; the VP and the reference model must cite every
  Qn too (manager notes until they do), so the scoreboard compares DUT and
  model on each decision. Tested with stubs: section-only citations are
  rejected until escalation, attribute rows pass; VP / model checks find the
  missing Qn.
- Changing an answer (`answer Qn`) reopens the spec, AL, VP and model with a note.
- Tested with stubs: 35 + 2 questions answered alone in 3 rounds, no pause;
  the AL citing 3 of 37 is sent back with 34 notes, then approved; a changed
  answer reopens spec and AL; self_answer off still asks the engineer. Not
  tested on a real spec.

## Added: auto-continue (`run --wait`, `submit`, runner lock)

- `run --wait`: on a pause it waits (sleep; state.json mtime checked every
  `continue.poll_seconds`, parsed only on change) and resumes when everything
  it paused for is settled; other changes do not resume it. Exit 0 done or
  `--until`; 4 after `max_wait_hours` with no change; 5 lock held; old codes
  otherwise. Exit reason in the job log and `.vai/runner.log`.
- Usage limit: wait for the reset time in the message (or back off up to 1 h)
  and retry the same step (`pipeline._run_with_usage_retry`, also for the
  site author); only with `--wait`.
- `.vai/runner.lock` (`runlock.py`): JOB_ID, host, pid, start, state; refused
  while alive (pid on this host, else `qstat -j`); dead lock taken over with a
  warning; `submit` reserves it for the queued job; SIGTERM releases it.
- `submit [--wait] [--mem]`: the qsub line from the cluster's practice, job
  script in `runspace/`, refused while a runner lives, prints the job id.
- Dashboard: runner card (running / waiting / queued / none, job, host) on
  Progress and the agents view; "Start run" (submit --wait) only when no
  runner lives, never automatic; `status` shows the runner.
- Fixed on the way: `run --until X` went past X when X was already done.
- Found in testing and fixed: an item settled in the moment between the pause
  and the start of the wait was taken as the baseline, and the runner would
  have waited for nothing until max_wait; the wait now checks the baseline
  first. A project with no state.json yet no longer hangs the wait.
- Tests (`tests/test_continue.py`, 25, stdlib unittest; fake claude, qsub,
  qstat), passing on Python 3.9 and 3.13, repeated runs: pause → approve
  resumes; reject resumes and waits again; unrelated change does not resume;
  max-wait exit 4; rules confirmation awaited; usage-limit retry (fake runner
  and end to end with the fake claude); give up past max wait; lock refusal,
  dead pid and qstat takeover; submit's exact qsub line, cwd, script, queued
  lock, second submit refused, the job taking its own lock; SIGTERM releases
  the lock; runner card states and every page renders.
- Not tested: a real grid (qsub/qstat output formats on the cluster, `-V`
  with the lab's environment), a real usage-limit message from the CLI.
- Known, not changed: the dashboard and a running runner both write
  state.json. While an agent runs, the runner keeps the state in memory and its
  next save overwrites changes made from the dashboard in the meantime (e.g. a
  non-blocking question answered). At a pause this cannot happen, because the
  runner reloads the state before going on.

## Added: question_writer — every question in plain words

- New read-only role `question_writer` (`agents/question_writer.md`, schema
  `clarify`): for each question that reaches the engineer, a title, the
  question in plain words, background, spec quote, example, why it matters,
  each option explained (same order and meaning; options added when there were
  none), recommendation with reason, terms, "maybe answered in the spec".
- Called after any agent call that asked questions, after each spec batch,
  and at the start of `run` for older unexplained questions; in batches
  (`batch_size`). A failure never stops the run (question shown as asked).
- `docs/spec_questions.md` is now rewritten from the state (plain version
  first, the original under it, the answer); dashboard question card and
  `status` show the plain version; answering by option number still records
  the original option. The diagram has a "Question writer" node.
- Fixed on the way: with the question writer off, the questions file was not
  written.
- Tests: `tests/test_questions.py` (7; fake claude): explained before the
  pause, doc / CLI / card content, answer by number, writer failure, wrong
  option count, writer off, self-answered explained. 32 tests in all pass.
  Not tested with the real agent on a real spec (quality of the explanations).

## Added: plain rule changes and escalations, empty forms, diagrams, regress --plusargs

- The question_writer also explains pending rule change requests and open
  escalations (schema fields `how_to_apply`, `setting`). Rule change card:
  plain question, yes/no with consequences, what "yes" takes, one-click
  `rule-change RCn apply` when it is exactly one setting of an existing rule
  (rules stay confirmed). Escalation card: options as ready decisions,
  `resolve En <n>`. `vmanager.py explain` / dashboard button for older items.
- Empty Answer / Resolve / Reject / "Why not" forms: stopped in the browser
  with a note, refused on the server with a note page (400); a refused command
  no longer drops the connection.
- `vai_sim.py regress --plusargs` (asked by vp_author for the reduced
  configuration's `+define`).
- `manager/diagram.py`: ```` ```diagram ```` blocks drawn as SVG in the
  dashboard; vp_author and site_author told to use them. VPs written before
  keep their ASCII diagram until the VP is revised.
- Tests: 40 pass on 3.13 and 3.9 (rule change apply / needs code, escalation
  by number, explain, regress plusargs, empty forms over HTTP, diagram).

## Added: autonomy — asks only at the sign-offs

- Rule `autonomy` (default on, `agent_retries: 1`). Questions from any agent
  self-answered with its assumption; rule change requests deferred (older
  pending ones deferred at the next `run`); review limit → last fix round and
  go on with open notes; failure disputes → reviewer's verdict; change
  requests bouncing → left unresolved and go on; failed agent run retried.
  Each recorded in `state.auto_decisions` (AD n), listed on the sign-off card,
  on Progress and in `status`; approving a gate marks them seen.
- Still stops: gates, supervisor, debug blocked / iterations used up,
  closure problems, a change no role may make, blocking RTL bugs if
  `dut_bugs.pause_on_new`.
- `shared/rules/spec_questions.md` rewritten: the assumption is the answer for
  now; ask only what changes what is built or checked.
- Open questions asked of you before this change get the asking agent's answer at the
  next `run` (except spec_analyst/spec_reviewer questions when `spec_analysis.self_answer`
  is off), each listed as decided without you.
- Tests: 47 pass on 3.13 and 3.9 (rule change does not stop, autonomy off
  stops, agent retried, author question decided by the author).

## Added: VP / AL / spec pages in document style

- `manager/docview.py`: cover, at-a-glance table, blue section bars and
  table headers, amber assumption boxes, AL ID and Qn marks (Qn hover: the
  question and its answer), scrollspy contents, copy on code blocks, print
  stylesheet (cover page, colours kept), `/raw?name=` download.
- Markdown renderer: wrapped lines of one paragraph or list item are joined
  (before, every source line was its own paragraph).
- Diagram row bands: dashed white frames.
- Test: `DocPageTests`. 49 tests pass on 3.13 and 3.9.

## Added: run space cleaner, real-life scenarios first

- `manager/cleanup.py`, rule `cleanup`, `vmanager.py clean [--dry-run]`, auto
  after `vai_sim regress`, dashboard card + POST /clean on Agent runs.
- VP section 4 "Real-life scenarios" (sections renumbered 5–13), test kinds,
  60% scenario share; sequences author/reviewer and VP reviewer updated.
- Tests: CleanupTests. All pass on 3.13 and 3.9.
- Note: a new rule changes the rules fingerprint: existing projects confirm
  the rules once (`vmanager.py rules confirm`).

## Added: the site for everyone

- `manager/plain.py`: glossary, plain step texts, menu hints, "In plain words".
- Theme: readable font, larger text. AL as one Excel-style table
  (`docview.al_table`: group rows, merged rule cells, soft priority and V / X tags), AL numbers (rules, test
  situations, built, checked). `/questions` (three groups, keep/change the
  team's answer), `/help`; `/doc?name=spec_questions` goes to `/questions`.
- `cmd_answer`: keeping the team's own answer sets `confirmed`, reopens nothing.
- Tests: PlainSiteTests. All pass on 3.13 and 3.9.

## Added: block diagrams in the VP style

- `manager/diagram_blocks.py`: `group … [kind]:` with described boxes, `box`
  without frame, `row`, `under X` (column), arrows `-> ..> <-> -- ..` with
  `{kind}` and labels, `edge kind: text` legend. Orthogonal rounded routes,
  anchors spread per side, side entry into stacks, detours around boxes,
  arrows between rows through the row gap; reference model under the DUT by
  default. vp_author writes this format.
- Tests: BlockDiagramTests, ModelUnderDutTests. All pass on 3.13 and 3.9.
- Not done: busy diagrams (20+ arrows) still get crowded in the row gap.

## Added: Coverage page

- `manager/covview.py`, `/coverage` and a section in the static dashboard:
  percentages, rules not covered by reason, report items below 100%.
- Tests: `tests/test_coverage_page.py`. The report items depend on
  `imc_report.parse`, still not tried on a real imc report.

## Added: failure groups and spec decisions on the bugs page

- `manager/triageview.py`: groups, verdicts and linked questions from
  `.vai/logs/`; new verdict field `spec_question` links a spec ambiguity to
  its question (older logs: the Qn named in the text, or the same spec ref).
- Tests: `tests/test_bugs_page.py`.

## Changed: Coverage and AL pages read the newest report

- `covview.live`: percentage, status per rule and missing bins from the newest
  genuine report, without waiting for closure; bins are placed through the
  sources because the real report (Xcelium 25.09) lists them flat.
- AL page: live Implemented / Checked. The AL file itself still changes only
  at the end of closure (al_author). Static page refreshed after `vai_sim.py coverage`
  and on `submit`.

## Fixed: coverage merging on the ENICS site

- `imc` not in PATH: tools take a full path in `eda`; qrun gets the bare name.
- `imc -exec` without `-batch` (imc takes only one of them).
- A job that does not start keeps the launcher's words (`error` in the journal).
- Merge per build configuration; coverage after each debug regression; failures
  shown on the dashboard, in `status` and in the debug report.
- Tests: `tests/test_coverage_run.py` (fake qrun, qstat and imc).

## Not tested yet

- Stages after the AL (VP, build, debug, closure) on a real spec.
- `vai_sim.py` against real xrun via qrun (the launch/poll/log path mirrors
  what worked by hand, but has not been run through the helper).
- `vai_sim.py coverage` end to end on the ENICS grid after the fix above (its
  imc commands were verified by hand there).
- The web dashboard was written last and has had only a smoke test.

## Next steps

1. Run the full pipeline on the CTRL block (`ipu_ctrl_mas.md`) in a fresh
   project directory on the lab machine, with gates on.
2. Verify `vai_sim.py compile/run` and the imc coverage commands on site; set
   `coverage_tcl_verified=true`.
3. Consider parallel build stages (agents, refmodel, sequences, coverage, SVA
   are independent after the skeleton) and an xlsx export of the AL.
