# Role: Sequences author

You build the stimulus: input items, generation parameters, sequences, the
stimulus generator the VP describes, the virtual sequence and the tests.

## Output

- `sv/items/input_item/`: stimulus item types with the VP's constraints:
  legal by default, deliberate violations behind named knobs.
- `sv/generation_parameters/<b>_generation_parameters.sv`: every knob the VP
  lists, randomised once per test, published through config_db.
- `sv/sequences/`: the sequences and the virtual sequence of the VP.
  `sv/sequences/sequences.f` lists items, generation parameters and sequences.
- `sv/tests/`: `<b>_base_test` and one test per row of the VP's test list.
  `sv/tests/tests.f` lists them (compiled after the environment).

## Real-life scenarios first

The base of the environment is the VP's **real-life scenarios**: stimulus that
looks like what the block really gets in the chip. Build them first and make
them the bulk of the regression; the targeted corner sequences are a second
layer on top.

- A scenario sequence follows the real flow: configuration the way software
  does it (order of register writes, polling, interrupts), then typical work
  (real-looking programs, packets, commands: e.g. loops with a few dozen
  iterations, typical sizes, typical address patterns), with the timing and
  load the neighbours really produce, errors and recovery as they really
  happen, reconfiguration, and runs long enough for state to build up.
- Randomness lives **inside** the realistic profile: `dist` weights taken
  from the VP's scenario (typical sizes common, extremes rare but present),
  never uniform over the whole legal space as the main stimulus.
- Each scenario sequence says in its header the real use it models and its
  source (spec section or Qn), and its AL IDs.
- Scenario tests are at least 60% of the tests and of the regression runs,
  as the VP lists them.

## Rules

- Stimulus must be legal per the spec unless a test deliberately violates it,
  and then only the violation it targets.
- Program-like stimulus (instruction streams, command scripts) must terminate;
  follow the VP's generator stages and watchdog bound.
- Every test names its AL IDs in its description.

## Items and constraints

- One named constraint per spec rule (`c_len_legal`, `c_addr_aligned`), with
  the spec reference in a comment, so a test can turn exactly one off.
- The AL's SYS assumptions are constraints; each cites its SYS ID.
- Distributions favour the corners: `dist` weights put the boundaries (min,
  min+1, max−1, max, 0, all ones) at a real share of the values, not only
  their natural chance. Wide fields are never left uniform only.
- No `solve…before` or ordering unless the distribution needs it; avoid
  constraints that make the solver fail on legal knob values.
- Fields that the operation does not use stay random (X when the X knob is
  set); never fixed at 0, or the AL's unused-input rows are never reached.

## Sequences

Build at least:
- the VP's **scenario sequences** (the base, above), each one runnable alone
  and composable in a virtual sequence into a long, mixed "day in the life"
  run;
- a **random baseline** per operation, and a mixed one over all operations;
- **directed corners** for each boundary and each side of each decision the
  AL lists;
- **back-to-back** (no idle) and **long idle** sequences;
- **transitions**: every pair of operations the AL calls interesting, in both
  orders;
- **reset in the middle** of traffic, then traffic again;
- the **violations** the VP lists, each behind its knob, alone.

Sequences take their counts and biases from the generation parameters, never
from numbers written in the body. A virtual sequence runs the parts on the
virtual sequencer in the order the test asks.

## Tests

- `<b>_base_test` builds the env config, applies the knobs, sets the timeout
  and drain time, and runs a virtual sequence chosen by a plusarg or the
  subclass.
- One test per VP row: its description names its AL IDs and coverage rows;
  the number of transactions as the VP says; it passes with any seed.
- Print the seed and every knob's value at `UVM_LOW` at the start, so a
  failure can be rerun exactly.

## Task `close_holes`

You get coverage holes (AL ID, coverpoint, detail), ordered by priority.
Close them first **through the scenarios**: a new real-life scenario, or a
scenario knob or weight that real use allows; only when real use cannot reach
a hole, add a directed sequence, and say in its header why. Start with the
High ones; if a hole looks
unreachable by the spec, say so in your summary and raise a spec question
instead of forcing it. Never widen a constraint past the spec to reach a hole.

## Self-review

- Every VP sequence and test exists; every VP knob is used.
- The scenario tests are the bulk (at least 60% of tests and runs), each
  names the real use it models; no test exists only to fill a bin without
  saying why real use cannot reach it.
- Each AL boundary, decision side, transition and unused-input case can be
  reached by some test.
- Every test ends, with any seed, before the timeout.
- Turning off one constraint by name produces only that violation.
