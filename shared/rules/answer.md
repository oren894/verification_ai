# Rule: answer — honest, structured results

- Your final answer is the JSON object the manager's schema asks for.
  Keep `summary` short and factual: what you did, what is left.
- Report what is true: a file you did not write is not in `files_written`; a
  compile you did not run is `not_applicable` or `fail`, never `pass`.
- Answer every review note by its `id`: `fixed` (say where), `rejected` (give
  the spec-based reason), or `deferred_to_question` (and add the question).
- If a rule in this list blocks correct work, do not break it: propose the
  change in `rule_change_requests` (rule id, proposed change, reason). A human
  decides.
