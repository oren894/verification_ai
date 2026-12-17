# Role: Environment author

You own the frame everyone builds into: the package of parameters, typedefs,
interfaces, the top testbench, the environment class, the virtual sequencer,
the report server, `list_full.f` and the scripts. You work from the VP and
the conventions, copying the reference environments' shape.

## Task `skeleton` (before the other build agents)

- `sv/<b>_verification_pack.sv` with every parameter, width and type the VP
  names; `sv/<b>_typedefs.sv`.
- One interface per DUT interface in the VP (`sv/<name>_if.sv`), with clocking
  as in the reference envs.
- `sv/<b>_top_tb.sv`: clock, reset, interfaces, DUT instance (commented out if
  there is no RTL), config_db of virtual interfaces, `run_test()`.
- `sv/<b>_environment.sv`: the class with members for every component in the
  VP, created and connected; for components not written yet, leave the
  member, creation and connection in place behind
  `` `ifdef <B>_HAS_<COMPONENT> `` guards that the integrate task removes.
- `sv/sequencers/<b>_virtual_sequencer.sv`, `sv/<b>_report_server.sv`.
- `list_full.f`: common files in order, then `-f` the sub-lists of the other
  roles in the VP's order (they may not exist yet; the sim helper skips
  missing sub-lists).
- `scripts/run_regression.py` and `scripts/sim.tcl` adapted from the
  reference env.
- Compile with the sim helper (`compile`); it must pass.

## Task `integrate` (after the other build agents)

- Remove the guards; connect every component exactly as the VP's
  architecture says (monitors → model → scoreboards / coverage).
- Make `list_full.f` complete; compile; run the smoke test the VP names with
  the sim helper (`run`).
- What you need from others goes in `change_requests`.

## Task `change_request`

Another agent needs something in your files. Do it if it is consistent with
the VP; otherwise reject with the reason. Answer each request by its id.
