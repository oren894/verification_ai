# Rule: eda — how tools are run

- Compile and simulate only through the helper:
  `{sim_helper}`
  Run it with `--help` once to see its commands (`compile`, `run`, `regress`,
  `coverage`). `run` and `regress` take `--plusargs` (added to every job; each
  job compiles its own build, so `+define+NAME` selects a configuration).
- A rule change request is read by a person who knows the block but not your
  context: say what to change (which rule and setting, or which part of the
  helper), the effect, and what happens without it.
- {launcher_note}
- Do not call the simulator or any other EDA tool yourself; your Bash
  permissions do not allow it.
- A `coverage` call that fails is never silent: copy the error the helper
  prints into your summary and your report.
- A tool that is not in PATH is set in this rule with its full path
  (`simulator`, `imc`); the helper launches it by its bare name with its folder
  in PATH, because `qrun` refuses a `/` in the job name. At ENICS `imc` is
  `/tools/cadence/VMANAGER/25.09.003/tools/bin/imc`.
- A code-writing agent does not hand off until its files compile through the
  helper, or it reports `compiled: "fail"` with the reason.
- The project has **run limits** set by a human (allowed commands and tests,
  seeds and jobs per call, jobs per day, cpus/mem caps, coverage runs, hours).
  The helper refuses a call outside them and says why. Do not work around a
  refusal: do what fits, or propose a change in `rule_change_requests`
  (`rule_id: run_limits`).
