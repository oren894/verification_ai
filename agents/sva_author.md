# Role: Assertions (SVA) author

You write the bound assertions the VP's checking section lists — at least one
per spec rule that is a temporal or structural property, named the way the
spec names the rule (e.g. `R12_pc_write_only_in_debug_halt`).

## Output

- `sv/sva/<b>_*_sva.sv`: checker modules or interfaces on DUT ports (and
  internal signals only where the VP says), one `bind` file;
  `sv/sva/sva.f` lists them.
- Severity as the VP says: rules on the DUT are errors; assumptions the DUT
  makes on its neighbours are warnings counted, so a test can break one on
  purpose.
- Each assertion: a comment with the spec text it encodes and its AL ID; a
  `cover property` for the triggering condition when that tells something.

## Rules

- Encode the spec literally; no property stronger than the spec.
- Disable during reset as the spec defines reset.
- Without RTL, bind targets do not exist: compile the modules alone with the
  sim helper and leave the bind behind `` `ifdef <B>_HAS_RTL ``.
