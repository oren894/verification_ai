# Coding conventions (from the reference environments)

Distilled from the team's previous environments (`rx-uvm-env/UVM_Training`, the
RX DMA environment, and the CTRL environment that grew from it). The project
config lists their paths under `reference_envs`: when in doubt, open the
matching file there and copy its shape. Consistency with them beats any
general UVM habit.

## Layout

```
<project>/
  list_full.f                     # top file list, run from runspace/ (paths are ../sv/...)
  dv_agent/                       # reusable IP agents (read-only)
  sv/
    <b>_verification_pack.sv      # every parameter and width lives here
    <b>_typedefs.sv
    <b>_environment.sv
    <b>_top_tb.sv
    <b>_report_server.sv
    <name>_if.sv                  # interfaces
    agents/<name>_agent/          # new agents, one dir each
    items/<kind>_item/            # one dir per item kind
    components/reference_model/
    components/scoreboard/
    components/coverage/
    sequencers/
    sequences/<kind>_sequence/
    generation_parameters/
    sva/
    tests/
  scripts/                        # run_regression.py, sim.tcl
  runspace/                       # simulation scratch (compile here)
  docs/                           # AL, VP, spec answers
```

`<b>` is the block prefix from the project config (e.g. `ctrl`, `rx`).
Every class, file and guard carries it: `ctrl_scoreboard`, `__CTRL_SCOREBOARD`.

## File lists

- `list_full.f` is owned by the environment agent. It includes common files
  in order, then one sub-list per owning role with `-f`:
  `-f ../sv/agents/agents.f`, `-f ../sv/components/reference_model/reference_model.f`,
  `-f ../sv/components/coverage/coverage.f`, `-f ../sv/sequences/sequences.f`,
  `-f ../sv/sva/sva.f`, `-f ../sv/tests/tests.f`.
- Each role owns and maintains its own sub-list, in dependency order, with one
  comment line per group of files, like `list_full.f` in the reference envs.
- Paths are relative to `runspace/` (`../sv/...`). `+incdir+../dv_agent` for IPs.

## File header (every .sv file)

```systemverilog
////////////////////////////////////////////////////////////////////////////////
//
// File name    : <file>.sv
// Project name : <project_name>
// Author       : <author>
// Date Created : <MM/YYYY>
// Company      : <company>
//
////////////////////////////////////////////////////////////////////////////////
//
// Description: <what it is and why, in full sentences, wrapped at 80 columns>
//
////////////////////////////////////////////////////////////////////////////////

`ifndef __<B>_<NAME>
`define __<B>_<NAME>

import uvm_pkg::*;
`include "uvm_macros.svh"
...
`endif
```

No packages per component: files are compiled in list order into `$unit`,
protected by include guards, as in the reference envs. Parameters and types
come from `<b>_verification_pack` (`<b>_verification_pack::NAME`).

## Class body order and section banners

```systemverilog
class <b>_scoreboard #(type T = uvm_object) extends uvm_scoreboard;

    /*-------------------------------------------------------------------------------
    -- UVM Macros.
    -------------------------------------------------------------------------------*/
    `uvm_component_param_utils(<b>_scoreboard #(T))

    /*-------------------------------------------------------------------------------
    -- Ports.
    -------------------------------------------------------------------------------*/

    /*-------------------------------------------------------------------------------
    -- Members.
    -------------------------------------------------------------------------------*/

    /*-------------------------------------------------------------------------------
    -- Constructor.
    -------------------------------------------------------------------------------*/
    function new (string name = "<b>_scoreboard", uvm_component parent = null);
        super.new(name, parent);
    endfunction

    /*-------------------------------------------------------------------------------
    -- Build Phase. / Connect Phase. / Run Phase. / <Function name>.
    -------------------------------------------------------------------------------*/
endclass
```

## Style

- 4-space indent, no tabs. Align declarations and assignments in columns.
- Always `this.` for members. Initialise handles to `null` in the constructor.
- Full descriptive names (`instructions_executed`, `branch_taken`), no
  abbreviations beyond the spec's own (`LR`, `CR`, `PC`).
- `typedef`s and widths from the pack; no magic numbers in components.
- Components are created with `::type_id::create("name", this)`; configuration
  goes through `uvm_config_db`; virtual interfaces are set in `<b>_top_tb`.
- Agents follow the `dv_agent` pattern: sequencer + driver + monitor,
  `bit is_master` selects active/passive, the monitor's analysis port is the
  agent's `data_export`. Drivers wait on `@(posedge vif.clk)` and never
  generate the clock; clock and reset belong to `<b>_top_tb`.
- Scoreboards use `uvm_analysis_imp_decl(_env)` / `(_dut)` with `env_port` /
  `dut_port` queues and compare in order, as `ctrl_scoreboard`.
- Randomisation knobs live in a `<b>_generation_parameters` object randomised
  once per test and published through config_db; sequences read it.
- The reference model receives inputs from monitors through analysis ports and
  publishes predicted items through `output_export` and coverage items through
  `coverage_export`.
- Coverage: one covergroup per subject, sampled from a coverage item written by
  the reference model; every coverpoint and cross carries `// AL: GRP-NN`.
- Messages: `uvm_info` with the component's name as ID; errors through
  `uvm_error`; the report server prints `S U C C E S S` / `F A I L E D` at the
  end (the regression script greps for it).
- Comments explain *why*, never restate the code.

## Simulation

- Compile and run only through the simulation helper named in the `eda` rule.
- Tests are selected with `+UVM_TESTNAME=<b>_<name>_test`; the seed with
  `-svseed`. A test passes when the log has `S U C C E S S` and no
  `UVM_ERROR`/`UVM_FATAL` count above 0.
