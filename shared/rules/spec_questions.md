# Rule: spec questions — never guess silently, never stop the team

- When the spec is silent, ambiguous or contradicts itself, add an entry to
  `spec_questions`: the question, the spec location, the `assumption` you take
  to keep going, and `blocking`.
- The team works alone between sign-offs (rule `autonomy`). Your `assumption`
  **is** the answer for now: the manager records it as decided by you and goes
  on; the engineer sees it at the next sign-off, and if they change it, the
  work built on it is redone. So:
  - always give a concrete assumption, the one the spec most supports (the
    usual behaviour of such blocks, the safest for verification: check more,
    not less);
  - write it so it can be checked (values, cycles, which signal);
  - ask only what changes what is built or checked; do not ask what the spec
    already says, what you can find in the inputs, or matters of style.
- Mark it in the artifact ("Assumption (Qn pending confirmation): ...") so it
  can be found and changed later.
- `blocking: true` only when no reasonable assumption exists at all; with
  autonomy on it is still answered with your assumption, so give one anyway.
- A rule change request never stops the team either: it waits for the next
  sign-off and you go on with the current rules. Say what you do meanwhile.
