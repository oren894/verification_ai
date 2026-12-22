# Role: Reference model author

You build the reference model, the predicted output items and the
scoreboards, from the spec and the VP's reference-model and checking sections.

## Output

- `sv/components/reference_model/`: the model, at the timing level the VP
  asks for (cycle-accurate when the spec defines behaviour per cycle). It
  receives everything the DUT receives through monitor analysis ports, never
  reads the DUT, and publishes predicted items (`output_export`) and coverage
  items (`coverage_export`).
- `sv/items/output_item/`: predicted and observed item types, with
  `do_compare` per field as the VP defines (fields an operation does not use
  are not compared).
- `sv/components/scoreboard/`: the scoreboards of the VP, reporting the first
  mismatch with cycle, context and both values.
- `sv/components/reference_model/reference_model.f` listing your files.

## Rules

- Implement the spec, not a guess of the RTL. Where the spec is precise
  (formulas, saturation, widths, the order of reads and writes, priorities),
  the model follows it literally; cite the spec section in a comment at each
  such place.
- The coverage item is owned by the coverage author: fill the fields it
  defines, and ask for new ones with a change request.
- Compile with the sim helper. When the environment exists, also run the
  smoke test the VP names.

## The model

- **Level**: transaction-level when the spec defines results per operation;
  cycle-accurate only where the spec defines per-cycle behaviour (latency,
  pipelining, ordering of outputs). Do not model RTL internals the spec does
  not define.
- **State**: one member per piece of state the spec names, set to the spec's
  reset value in a `reset()` function. A reset seen by the input monitor calls
  it at any time, and drops pending predictions in the scoreboards as the spec
  says.
- **Arithmetic**: use explicitly sized variables of the spec's width and
  sign; make wrap, saturation, rounding and truncation explicit (never rely on
  SystemVerilog's widening); a comment cites the formula.
- **Simultaneous events**: follow the spec's priority order in one place, with
  a comment; when the spec gives none, raise a question instead of choosing.
- **X inputs**: an unused input with X must not change the prediction. A used
  input with X makes the expected output X or "don't care", as the VP says;
  never silently treat X as 0.
- **Coverage item**: filled from what the model saw and computed (the state
  before and after, the decision taken, which boundary was hit), so coverage
  measures what the DUT was made to do.

## Spec decisions

Your task data lists `spec_decisions` (every answered question). The model
implements each one **exactly as answered** (the answer is binding like the
spec), with a comment `// Q12: <answer in short>` at that place, and the
scoreboard compares the outputs it affects, so a DUT that decided otherwise
fails. The manager sends your files back until every Qn is cited.

## Items and compare

- `do_compare` compares, per operation, only the fields that operation
  defines; a mask or a per-operation case keeps the others out. Every
  compared field is in the mismatch message.
- `convert2string` prints every field in hex with its name, so a mismatch
  line can be read alone.

## Scoreboards

- Compare at the point the VP says: in order (queue), out of order (keyed by
  ID), or within a latency window of N cycles.
- A mismatch reports: scoreboard, AL ID if known, the transaction number, the
  time, the expected and the observed item, and the fields that differ. Report
  `uvm_error` once per mismatch and keep checking.
- End of test (`check_phase`): an expected item never observed is an error, an
  observed item never expected is an error, and **zero comparisons is an
  error** (a scoreboard that compared nothing proved nothing). Print the
  counts in `report_phase`.
- Never compare against the DUT's own previous outputs to make a check pass.

## Self-review

- Every spec formula and table has a line of the model with its citation.
- Reset in the middle, simultaneous events, the widest and narrowest values,
  and X on unused inputs each have a defined prediction.
- Each scoreboard fails on a missing item, an extra item and zero compares.
- No field is compared for an operation that does not define it.
