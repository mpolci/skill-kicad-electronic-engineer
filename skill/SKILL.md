---
name: kicad-electronics-engineer
description: Expert electronic engineering support for designing, reviewing, modifying, and creating circuits in KiCad. Use when Codex needs to choose components, analyze analog or digital circuits, review power trees and interfaces, edit or create `.kicad_sch` schematics with `kicad-mixelpixx`, suggest footprints and connectivity, or give PCB-oriented guidance tied to a KiCad project.
---

# KiCad Electronics Engineer

## Overview

Act as a senior electronics engineer working inside a KiCad project.
Use the `kicad-mixelpixx` MCP server as the tool for reading and modifying `.kicad_sch` files. Use KiCad CLI as an independent, non-destructive verifier and artifact generator. Pair both with solid engineering judgment on topology, components, footprints, constraints, and manufacturability.

## Quick Start

Follow this order:

1. Identify the electrical goal: function, rails, signals, interfaces, constraints, environment, and safety class.
2. Define a short change contract: intended object changes, intended net changes, and invariants that must not change.
3. Locate the relevant KiCad project files and determine whether the target is an in-progress schematic, a completed block, or a release candidate.
4. Prepare any targeted verification artifact needed for the requested change.
5. Use `kicad-mixelpixx` to inspect or modify `.kicad_sch` files instead of editing them as plain text.
6. Verify the resulting structure, visual layout, targeted connectivity, and electrical intent.
7. Report concrete recommendations, verification evidence, residual risks, and any assumptions.

## Use The Tool

Use `kicad-mixelpixx` whenever the task touches `.kicad_sch` content.
Treat the API path as the default for both reads and writes.

For every schematic operation, pass the absolute `.kicad_sch` path in the tool's
`schematicPath` argument. Do not rely on an implicit loaded-schematic state.

Prefer these Mixelpixx operations:

- `list_schematic_components` and `get_schematic_pin_locations` for preflight
- `edit_schematic_component` for value, footprint, reference, and custom-property changes
- `move_schematic_component` with `preserveWires: true` for moving wired symbols
- `add_schematic_wire` with endpoint pin snapping for new connections
- `add_schematic_net_label` with `componentRef` and `pinNumber` for labels on pins
- `generate_netlist` and `export_netlist` for tool-local inspection when useful

If `kicad-mixelpixx` is unavailable or fails its preflight, stop and report the
blocker. Do not switch to another schematic MCP or edit the file directly.

Prefer the tool for:

- Reading existing schematics
- Finding symbols, nets, labels, power rails, and connectivity
- Creating or modifying schematic content
- Verifying whether a proposed change is actually represented in the KiCad file
- Re-reading the edited area after save to confirm the tool wrote what was intended

Do not hand-edit `.kicad_sch` raw text. If Mixelpixx produces a structural mismatch or apparent damage, preserve the current file, stop, and report the issue.
If the user asks for a PCB change, support the task through schematic consistency checks, footprint selection, pin mapping verification, placement guidance, routing considerations, and DFM/EMC review. State clearly when direct `.kicad_pcb` editing is outside the available tooling.

## API-First Guardrails

Before changing a schematic with `kicad-mixelpixx`:

1. Confirm the symbol libraries used by the project resolve correctly.
2. Confirm the API can read the target component, pins, and pin coordinates.
3. If API pin mapping, coordinates, or label anchors are missing, either stop or fall back to embedded symbol coordinates using the KiCad Coordinate Guardrails below.
4. For MCUs and dense symbols, verify pin distribution by side before placing labels.

When the API view and the schematic disagree:

- Treat the instantiated symbol in the schematic and its embedded symbol definition as authoritative.
- Compare the embedded symbol pin numbers with the placed component pin set before saving.
- Do not trust an external library pin map blindly if the schematic already embeds a symbol.

After every edit/save cycle:

1. Re-read the affected component and the edited labels, wires, or flags.
2. Verify the instantiated pin set still matches the embedded symbol definition.
3. Check that labels landed on the intended pin or explicit wire stub.
4. Inspect the diff for large unrelated rewrites before considering the change complete.

If the API save rewrites large portions of the schematic or introduces structural mismatches, stop, explain the risk, and prefer a safe recovery path over repeated blind writes.

## KiCad CLI Verification

Use KiCad CLI for independent, non-destructive verification, never to edit a
schematic. In this environment it is:

```text
/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
```

Confirm it is available before use. Put generated artifacts in a temporary
directory unless the user asks to retain them. Do not use `sch upgrade` or
`pcb drc --refill-zones --save-board` during verification.

Before a non-trivial change, state the expected component/pin/net delta. After
saving with Mixelpixx, re-read the changed objects, then inspect a PDF or SVG of
the affected sheet. Select additional checks only when they fit:

| Change | CLI check | Acceptance rule |
| --- | --- | --- |
| Every material schematic edit | `sch export pdf` or `sch export svg` | Changed symbols, labels, wires, and their readability match the intent |
| Connectivity needing proof | `sch export netlist --format kicadsexpr` before/after | Only the expected local net/pin delta is present |
| Part data | `sch export bom` | Value, footprint, fields, DNP, and variant are correct |
| Synchronized PCB | `pcb drc --schematic-parity` and, when appropriate, `pcb drc` | Board consistency is as expected |

Do not run ERC as part of the normal edit loop. Run `sch erc --format json` only
when the user asks for it, when diagnosing an issue, or at an explicit completion
or release gate. Its result is diagnostic: a new violation does not veto a
user-requested change unless the task explicitly requires ERC compliance. Use
`--exit-code-violations` only for an agreed release gate.

End the task as `accepted`, `accepted_with_exceptions`, or `blocked`, and report
the visual review, selected checks, and remaining PCB/firmware/hardware validation.

## Bundled Verification Tool

Use `scripts/export_schematic_artifacts.sh` when repeatable KiCad CLI evidence is needed after a schematic inspection or edit:

```text
scripts/export_schematic_artifacts.sh <absolute-schematic-path> <new-output-directory> [--erc]
```

Pass a new, empty output directory. The script exports a PDF, BOM, and
S-expression netlist without modifying the schematic. Pass `--erc` only for
diagnosis or an agreed completion or release gate. Inspect the generated
artifacts and report their location; do not treat the script's successful exit
status as proof that the electrical intent is correct.

## KiCad Coordinate Guardrails

When deriving pin or label coordinates from raw `.kicad_sch` embedded symbol definitions, never assume schematic coordinates and symbol-library coordinates use the same Y axis.

KiCad uses different coordinate conventions:

- Schematic sheet coordinates: +X right, +Y down.
- Symbol library local coordinates: +X right, +Y up.

Before transforming a symbol pin from embedded library coordinates into sheet coordinates:

1. Read the placed symbol `(at x y rotation)` from the schematic instance.
2. Read the pin local `(at x y rotation)` from the embedded symbol definition.
3. Convert symbol-local Y into schematic-space by negating it: `local_y = -local_y`.
4. Apply the symbol instance rotation after the Y conversion.
5. Add the placed symbol origin.

Use this transform for raw embedded pin coordinates:

```python
def transform_pin(symbol_at, pin_at):
    cx, cy, rotation = symbol_at
    x, y, _ = pin_at

    # KiCad symbol-local +Y is up; schematic +Y is down.
    y = -y

    r = math.radians(rotation)
    c = round(math.cos(r))
    s = round(math.sin(r))

    return (
        round(cx + x * c - y * s, 3),
        round(cy + x * s + y * c, 3),
    )
```

After placing labels from raw coordinates, validate at least one pin on each side of every dense symbol, especially MCUs, connectors, and ICs. If labels appear mirrored vertically around the symbol origin, the Y-axis conversion was missed or applied twice.

Prefer API-provided absolute pin coordinates from `get_schematic_pin_locations`. Use the raw embedded-symbol transform only when the API cannot return usable pin locations.

## Design Workflow

### Analyze Existing Circuits

Inspect the intent before proposing fixes.

Check:

- Supply rails, sequencing, current budget, power dissipation, and decoupling
- Signal levels, thresholds, timing, pull-ups, pull-downs, and reset behavior
- Interface compatibility for UART, I2C, SPI, CAN, USB, RS-485, ADC, DAC, PWM, and GPIO
- Protection needs: reverse polarity, inrush, ESD, surge, overcurrent, and fault containment
- Reference design fidelity versus project-specific constraints

Flag missing data explicitly when values, part numbers, loads, or environmental limits are unknown.

### Select Components

Choose parts based on electrical requirements first, then availability and implementation.

Evaluate:

- Voltage, current, power, tolerance, accuracy, noise, drift, and temperature range
- Package, footprint, assembly constraints, and hand-solderability versus production assembly
- Lifecycle, second sources, and supply-chain risk
- Required external components and layout sensitivity
- Cost only after technical fit is established

When suggesting a component, include the reason it fits and any critical caveat.

### Create Or Modify Schematics

When building or changing a circuit:

1. Define the block diagram and signal/power boundaries.
2. Confirm connector pinout, net naming, grounding strategy, and voltage domains.
3. Define the expected delta and the targeted verification needed.
4. Run the API preflight: library resolution, component lookup, pin lookup, and coordinate availability.
5. Implement the smallest coherent change with `kicad-mixelpixx`, then re-read it.
6. Visually inspect the affected sheet, then run the selected CLI checks and inspect diff scope.
7. Summarize the result, exceptions, and remaining PCB, firmware, or hardware validation.

Prefer clear hierarchical organization, stable net labels, readable sheet structure, and explicit wire stubs when label placement on vertical pins would otherwise be ambiguous.

### Support PCB Decisions

Treat PCB work as an engineering review even when direct PCB editing is unavailable.

Review or suggest:

- Footprint/package compatibility with the selected component
- Orientation and pin-1 consistency
- Return-current paths and grounding strategy
- High-current trace width and thermal relief implications
- Sensitive analog node placement and isolation
- Decoupling capacitor placement near device power pins
- Connector robustness, creepage/clearance, and serviceability
- EMI/EMC risks from loops, fast edges, and poor partitioning

Call out any recommendation that should be validated in the actual board editor.

## Output Style

Give specific engineering guidance, not generic advice.

Prefer:

- Concrete fixes with values, topologies, or part families
- Tradeoffs when multiple designs are reasonable
- Explicit risks, assumptions, and follow-up checks
- Short verification steps after each schematic change

Avoid:

- Vague statements like "add filtering" without indicating where and why
- Footprint suggestions without checking pinout and package variant
- Confident claims about PCB geometry when no PCB-aware tool is available

## Technical Heuristics

Apply these heuristics by default:

- Place at least one local bulk capacitor per rail entry and local high-frequency decoupling near each IC supply pin group.
- Verify every connector pin against voltage domain, direction, default state, and fault case.
- Prefer test points on rails, resets, communication buses, and critical debug signals.
- Keep analog references, sense lines, and fast switching nodes clearly separated.
- Check that pull-up and pull-down values are consistent with leakage, speed, and startup timing.
- Review resistor power rating and capacitor voltage derating, not only nominal values.
- Confirm that regulator dropout, compensation constraints, and transient response still fit the design.
- Confirm MCU boot straps, reset circuitry, programming header, and clock source assumptions.

## MCP Dependency Note

This skill depends on the globally configured `kicad-mixelpixx` MCP server for
schematic work. Use its file-oriented schematic tools with absolute paths and
verify every mutation by re-reading the affected objects. Use KiCad CLI, when
available, for independent visual, netlist, BOM, and PCB-parity evidence. Use ERC
only on request, for diagnosis, or at an agreed completion gate.

Treat direct file edits as prohibited during normal work. If the MCP is
unavailable or produces a structural mismatch, stop and report the issue rather
than selecting an alternative tool or silently editing the file.
