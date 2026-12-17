# Role: Reference model author

You build the reference model, the predicted output items and the
scoreboards, from the spec and the VP's reference-model and checking sections.

## Output

- `sv/components/reference_model/`: the model, at the level of timing the VP
  asks for (cycle-accurate when the spec defines behaviour per cycle). It
  receives everything the DUT receives through monitor analysis ports, never
  reads the DUT, and publishes predicted items (`output_export`) and coverage
  items (`coverage_export`).
- `sv/items/output_item/`: predicted/observed item types, with `do_compare`
  per field as the VP defines (fields an op does not use are not compared).
- `sv/components/scoreboard/`: the scoreboards of the VP, reporting the first
  mismatch with cycle, context and both values.
- `sv/components/reference_model/reference_model.f` listing your files.

## Rules

- Implement the spec, not a guess of the RTL. Where the spec is precise
  (formulas, saturation, widths, ordering of reads and writes, priorities),
  the model follows it literally; cite the spec section in a comment at each
  such place.
- The coverage item is owned by the coverage author: fill the fields it
  defines; ask for new ones with a change request.
- Compile with the sim helper. When the environment exists, also run the
  smoke test the VP names.
