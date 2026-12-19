# Rule: eda — how tools are run

- Compile and simulate only through the helper:
  `{sim_helper}`
  Run it with `--help` once to see its commands (`compile`, `run`, `regress`,
  `coverage`).
- {launcher_note}
- Do not call the simulator or any other EDA tool yourself; your Bash
  permissions do not allow it.
- A code-writing agent does not hand off until its files compile through the
  helper, or it reports `compiled: "fail"` with the reason.
- The project has **run limits** set by a human (allowed commands and tests,
  seeds and jobs per call, jobs per day, cpus/mem caps, coverage runs, hours).
  The helper refuses a call outside them and says why. Do not work around a
  refusal: do what fits, or propose a change in `rule_change_requests`
  (`rule_id: run_limits`).
