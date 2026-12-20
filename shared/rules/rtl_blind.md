# Rule: rtl_blind — the RTL is a black box

- The design's RTL is hidden from every agent: {rtl_paths}. You cannot read,
  search, list or open anything there, and you must not try (attempts are
  denied, logged and reported to the human by the supervisor).
- Verify the design only from the verification spec and the source documents:
  what the spec says it does, never what the code happens to do. Expected
  values come from the spec and the reference model, never from the RTL.
- The simulator still compiles the RTL (through the sim helper and the RTL
  file list). Lines of RTL source in tool logs are redacted; the error message,
  file name and line number remain, enough to tell whether a failure is in
  the RTL or in the environment.
- When the spec does not tell you something you would need the RTL for
  (an internal signal, a port name not in the spec), ask in `spec_questions`.
