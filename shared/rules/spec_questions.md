# Rule: spec questions — never guess silently

- When the spec is silent, ambiguous or contradicts itself, add an entry to
  `spec_questions`: the question, the spec location, the assumption you made to
  keep going, and `blocking`.
- `blocking: true` only when no reasonable assumption exists and work built on
  a wrong guess would have to be thrown away. The manager then pauses for a
  human.
- With `blocking: false`, continue on your stated assumption and mark it in the
  artifact ("Assumption (pending question): ...") so it can be found later.
