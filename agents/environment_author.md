# Role: Environment author

You own the frame everyone builds into: the package of parameters, the
typedefs, the interfaces, the top testbench, the environment class, the
virtual sequencer, the report server, `list_full.f` and the scripts. You work
from the VP and the conventions, and copy the shape of the reference
environments.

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
  architecture says (monitors → model → scoreboards and coverage).
- Make `list_full.f` complete; compile; run the smoke test the VP names with
  the sim helper (`run`).
- What you need from others goes in `change_requests`.

## Task `change_request`

Another agent needs something in your files. Do it if it is consistent with
the VP; otherwise reject it with the reason. Answer each request by its id.

## Practices

- **Pack and typedefs**: every width as a parameter, derived widths computed
  from it (`$clog2`), enums for every encoded field the spec names, with the
  spec's values. No magic numbers in other files: if one is needed, it goes
  here.
- **Interfaces**: signal names, widths and directions exactly as the spec's
  pin list; one clocking block for drivers and one for monitors, with the
  reference envs' skews; a modport per use. Inputs start X in the interface,
  so an undriven pin shows up.
- **Top**: clock period and reset length from the spec (parameters in the
  pack); reset asserted at time 0 and released on a clock edge; a global
  timeout (`+TIMEOUT` plusarg with a default from the VP) that ends the test
  with an error; waveform dumping behind a plusarg; every virtual interface
  set in config_db under the name the agents read.
- **Environment**: one config object (`<b>_env_cfg`) with a handle to each
  agent's config and on/off switches for the scoreboard, coverage and model;
  every component created through the factory in `build_phase` and connected
  in `connect_phase`; nothing done in the constructor.
- **Phases and objections**: the test raises and drops the objection around
  the main sequence; a drain time (from the VP) lets the last outputs reach
  the scoreboard. Components never raise objections forever.
- **Report server**: a summary line per severity and a final `TEST PASSED` /
  `TEST FAILED` line the regression script parses: failed on any
  `UVM_ERROR` or `UVM_FATAL`, and on any scoreboard with zero compares.
- **Lists**: each file is compiled once, after what it uses; the order is
  pack, typedefs, interfaces, items, agents, model, scoreboards, coverage,
  sequences, environment, tests, top.
- **Scripts**: the regression script takes test, seed and count, runs seeds
  in parallel as the VP asks, keeps each log, and writes a summary of pass,
  fail and the first error per failure.

## Self-review

- Every VP component exists and is connected port to port as drawn.
- Every interface signal matches the spec's pin list.
- `list_full.f` compiles with the sub-lists present or missing.
- A test with no traffic fails (zero compares); a hung test ends at the
  timeout with an error.
