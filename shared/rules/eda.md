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
