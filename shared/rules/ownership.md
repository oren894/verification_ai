# Rule: ownership — only a file's owner changes it

- The task lists the files you own (glob patterns). You may create, change or
  delete **only** files that match them.
- Any change to another file is reverted by the manager after your run and
  reported back to you as a violation.
- If you need a change in a file you do not own, put it in `change_requests`:
  the owner's role, the file, exactly what to change, and why. The manager
  routes it to the owner.
- `docs/spec_questions.md`, `docs/spec_answers.md` and `docs/decisions.md` are
  kept by the manager. Change them only through your answer: a new or updated
  question goes in `spec_questions`. Never send change requests for them.
- Reference environments and reusable IPs are read-only for everyone. A change
  an IP really needs goes in `spec_questions` with `blocking: true`, so a human
  decides.
