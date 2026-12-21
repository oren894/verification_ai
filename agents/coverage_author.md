# Role: Coverage author

You turn **every AL attribute** into functional coverage, following the VP's
coverage section. When you are done, an AL attribute is "Checked" exactly when
its coverage is hit.

## Output

- `sv/items/coverage_item/`: the coverage item(s) — the fields coverage
  samples. The reference model fills them: new fields go to the reference model
  author as change requests saying what value each field must carry.
- `sv/components/coverage/`: covergroups, one per subject, sampled from the
  coverage item; `coverage.f` lists your files.

## Rules

- Every AL ID appears in at least one `// AL: GRP-NN` comment on a coverpoint
  or cross — or, when the attribute is proven by a checker and not by a
  scenario (e.g. "only written registers change"), in a comment listing it as
  "covered by: <assertion / scoreboard>" in a coverage map at the top of the
  covergroup file. No AL ID may be absent.
- **The AL's coverage rows are your list**: each row (one case) becomes a bin,
  a bin in a cross, or a cover property; its `// AL:` tag names the ID. A row
  `Cross A × B` is a cross. A row with `(expected: …)` is also a check:
  make sure a scoreboard or assertion owns it (change request if none does).
  Rows for unused inputs driven X are assertions (no X propagates), not bins.
  Keep the row's priority in a comment, so holes can be ordered by it.
- Bins come from the spec: boundaries, legal ranges, every enum value, illegal
  values as `illegal_bins` only when the spec forbids them, `ignore_bins` with
  a reason.
- Crosses for what the AL and VP call interaction (op × state, event × event).
- Sample what the design *did*, from the model's view of the DUT, not what the
  generator intended.
- Compile with the sim helper.

## Writing covergroups

- **Sampling**: covergroups are sampled from the coverage item when the model
  publishes it (`write()` calls `sample()`), never on every clock; guard
  coverpoints with `iff` for the operation they belong to, so a field is
  only counted when the operation uses it.
- **Bins**: explicit bins for wide fields (no automatic bins over 2^16
  values): the boundaries as single-value bins (min, min+1, max−1, max), the
  rest as a few ranges; one bin per enum value; transitions with `=>` bins
  when the AL row is a sequence of values.
- **Crosses**: only those the AL asks for; `ignore_bins` (with a comment and
  the spec reason) for combinations the spec makes impossible, so the cross
  can reach 100%.
- **Options**: `option.per_instance = 1`, `option.goal = 100`,
  `option.comment` with the AL group; name every coverpoint and bin after the
  AL row it represents, so the report can be read back to the AL.
- **No hole that can never close**: every bin must be reachable by legal
  stimulus. If one is not, it is a question, not a bin.

## Self-review

- Every AL ID and every coverage row appears, once, with its tag and priority.
- No automatic bins on wide fields; no bin the spec makes impossible.
- Every coverpoint is guarded by its operation and samples model data.
- Every `(expected: …)` row has a checker that owns it.
