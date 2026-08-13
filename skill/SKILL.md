---
name: kicad-electronics-engineer
description: Expert electronic engineering support for designing, reviewing, modifying, and creating circuits in KiCad. Use when Codex needs to choose components, analyze analog or digital circuits, review power trees and interfaces, edit or create `.kicad_sch` schematics with `kicad-mixelpixx` or the bundled direct-pin net-label tool, suggest footprints and connectivity, or give PCB-oriented guidance tied to a KiCad project.
---

# KiCad Electronics Engineer

## Overview

Act as a senior electronics engineer working inside a KiCad project.
Use the bundled standalone script for every supported direct-pin local/global
net-label change, whether the request contains one label or many. Use the
`kicad-mixelpixx` MCP server for reading and for all other schematic changes.
Use KiCad CLI as an independent, non-destructive verifier and artifact
generator. Pair these tools with solid engineering judgment on topology,
components, footprints, constraints, and manufacturability.

## Quick Start

Follow this order:

1. Identify the electrical goal, affected scope, constraints, and design maturity.
2. Read the project instructions and the owning documents relevant to the affected components, nets, or board area.
3. For a non-trivial edit, define the intended object and net changes plus the invariants that must not change.
4. For one or more supported direct-pin net-label operations, read
   [`references/add-netlabels.md`](references/add-netlabels.md) and use its
   standalone script. For every other `.kicad_sch` mutation, use
   `kicad-mixelpixx` instead of editing the file as plain text.
5. Implement the smallest coherent change.
6. Verify the affected structure and electrical intent with checks proportional to the change and its risk.
7. Report the result, evidence, assumptions, and residual risks concisely.

Scale investigation and verification to the scope and risk of the request. Do
not turn a local edit into a full design audit. Inspect and modify only the
affected components, nets, and authoritative documents. Report unrelated
discrepancies without fixing them. Reserve broad document, netlist, PCB, and
release checks for requests that require them.

## Project Documentation And Source Of Truth

Follow project instructions when they define source-of-truth conventions.
Otherwise use the ownership map below. Match documents by purpose and project
scope, not only by exact filename: names may be plain, such as `bom.md`, or
qualified with a device, variant, or experiment name.

| Document | Owned information |
| --- | --- |
| `bom*.md` | Component selection and implementation identity: references, values, manufacturer and part numbers, package or footprint, quantities, variants, DNP state, and sourcing-critical notes |
| `netlist*.md` | Intended electrical connectivity: net names, component and connector pin assignments, signal direction, voltage domains, interfaces, and power connections |
| `pcb_design_rules*.md` | Physical implementation constraints: stackup, placement, routing, trace and via sizing, clearances, grounding and return paths, EMI/EMC, thermal, mechanical, and manufacturing rules |
| `overview*.md` | Project scope, functional goals, architecture, major design decisions, system-level constraints, variants, and design rationale |
| `validations*.md` | Verification plans and evidence: calculations, simulations, measurements, test results, pass/fail status, exceptions, and unresolved validation work |

Keep each fact in its owning document:

- Avoid duplicating information across documents when a cross-reference is sufficient.
- Repeat information only when implementation or validation would otherwise be ambiguous, and identify the owning document.
- Record validation evidence in `validations*.md`; do not use validation results as an alternative design definition.
- When editing or reviewing `netlist*.md`, ensure it accounts for every component listed in the applicable `bom*.md`. Document each connection or explicitly mark the component as unconnected, non-electrical, or not fitted.

Read only the owning documents needed for the requested work. If an owning
document and the KiCad implementation conflict within the affected scope, apply
any precedence defined by the project. If precedence is unclear or resolution
would materially change the requested design, report the exact conflict and ask
for a decision. Report out-of-scope conflicts without fixing them.

Update an owning document only when the requested change intentionally changes
design intent and the project workflow requires it to stay in sync. Do not
create missing documentation unless the user requests it or the project
instructions require it. Never change a document merely to rationalize an
existing KiCad mismatch.

## Direct Pin Net Labels

For every supported operation that adds or reconciles a local/global label
directly on a component pin, use `scripts/add_netlabels.py`. Read
[`references/add-netlabels.md`](references/add-netlabels.md) before invoking
it. The script is the approved exception to the API-first mutation workflow:
it operates without `kicad-mixelpixx` or a running KiCad process, validates the
entire batch atomically, and is idempotent.

A JSON array containing one operation is a one-item batch. Do not route that
operation through Mixelpixx merely because only one label was requested.

Use it only within its documented KiCad 10 format, root-sheet, label-type, and
geometry limits. It does not inspect the connected net, grid, or collision
geometry. After a geometry or connectivity-relevant batch, verify the changed
area with KiCad CLI netlist and SVG/PDF exports.

## Use The Schematic API

For all schematic reads and mutations outside the supported direct-pin
net-label scope, use `kicad-mixelpixx`. Treat the API path as the default for
both reads and writes.

For every schematic operation, pass the absolute `.kicad_sch` path in the tool's
`schematicPath` argument. Do not rely on an implicit loaded-schematic state.

Prefer these Mixelpixx operations:

- `list_schematic_components` and `get_schematic_pin_locations` for preflight
- `edit_schematic_component` for value, footprint, reference, and custom-property changes
- `move_schematic_component` with `preserveWires: true` for moving wired symbols
- `add_schematic_wire` with endpoint pin snapping for new connections
- `generate_netlist` and `export_netlist` for tool-local inspection when useful

Do not use `add_schematic_net_label` as an alternate path for a supported
direct-pin label. This rule applies equally to one-item and multi-item batches.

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

## Schematic API Guardrails

Choose the preflight checks that match the operation:

- For property-only edits, confirm the target component and current property value.
- For symbol creation or replacement, confirm that the required libraries resolve and that the instantiated pin set is correct.
- For moves and wires, confirm the target pins and usable absolute pin coordinates.
- For supported direct-pin net labels, use the standalone tool and its documented
  exact pin resolution instead of assembling repeated API label calls.
- For label placement on MCUs or dense symbols, verify pin distribution by side.
- If pin coordinates or label anchors are missing, either stop or use the embedded-symbol fallback in the KiCad Coordinate Guardrails below.

When the API view and the schematic disagree:

- Treat the instantiated symbol in the schematic and its embedded symbol definition as authoritative for interpreting the current KiCad artifact only.
- Do not let that implementation-level authority override the canonical project documents.
- Compare the embedded symbol pin numbers with the placed component pin set before saving.
- Do not trust an external library pin map blindly if the schematic already embeds a symbol.

After each mutation, re-read the affected objects and inspect the diff for
unrelated rewrites. Verify pin sets after symbol creation or replacement, and
verify label or wire attachment after connectivity edits. Do not run
coordinate-specific checks for property-only changes.

If the API save rewrites large portions of the schematic or introduces structural mismatches, stop, explain the risk, and prefer a safe recovery path over repeated blind writes.

## KiCad CLI Verification

Use KiCad CLI for independent, non-destructive verification when the change
needs evidence beyond an API re-read. Treat adding or moving symbols, fields,
wires, or net labels as requiring visual evidence. Never use the CLI to edit a
schematic. In this environment it is:

```text
/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
```

Confirm it is available before use. Put generated artifacts in a temporary
directory unless the user asks to retain them. Do not use `sch upgrade` or
`pcb drc --refill-zones --save-board` during verification.

Select checks based on the affected artifact and risk; do not run every check by
default:

| Change | CLI check | Acceptance rule |
| --- | --- | --- |
| Geometry, labels, or layout changed | `sch export pdf` or `sch export svg` | Changed objects are readable, correctly attached, and free of unintended overlaps |
| Connectivity needing proof | `sch export netlist --format kicadsexpr` before/after | Only the expected local net/pin delta is present |
| Part data needing independent confirmation | `sch export bom` | Value, footprint, fields, DNP, and variant are correct |
| Change affecting a synchronized PCB | `pcb drc --schematic-parity` and, when appropriate, `pcb drc` | Board consistency is as expected |

Do not run ERC as part of the normal edit loop. Run `sch erc --format json` only
when the user asks for it, when diagnosing an issue, or at an explicit completion
or release gate. Its result is diagnostic: a new violation does not veto a
user-requested change unless the task explicitly requires ERC compliance. Use
`--exit-code-violations` only for an agreed release gate.

For an explicitly requested design review or release gate, state whether the
result is `accepted`, `accepted_with_exceptions`, or `blocked`. For ordinary
work, summarize only the checks performed and any relevant residual risks.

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

For a new circuit or topology-level change:

1. Define the block diagram and signal/power boundaries.
2. Confirm connector pinout, net naming, grounding strategy, and voltage domains.
3. Define the expected delta and the targeted verification needed.
4. Apply the relevant API preflight and independent checks described above.

For a local modification, skip architecture-level steps that do not influence
the requested result and inspect only the affected objects and nets.

Use simple provisional placement and do not reorganize the surrounding sheet
unless the user requests layout work. Keep new or modified objects free of
unintended overlaps. For supported direct-pin net labels, use the standalone tool;
it derives the cardinal orientation and justification. Render the affected area
and correct only the new or modified objects.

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

Apply only the heuristics relevant to the requested scope and design maturity.
Use them as review prompts, not as automatic requirements, and do not add
components or features solely to satisfy a heuristic.

- Check whether the affected rail needs local bulk capacitance and high-frequency decoupling near its IC supply pins.
- Verify affected connector pins against voltage domain, direction, default state, and relevant fault cases.
- Consider test points when debugging, manufacturing, or service requirements justify them.
- Keep affected analog references, sense lines, and fast switching nodes appropriately separated.
- Check relevant pull-up and pull-down values against leakage, speed, and startup timing.
- Review resistor power rating and capacitor voltage derating where those components are in scope.
- Confirm regulator dropout, compensation constraints, and transient response when changing the power path.
- Confirm MCU boot straps, reset circuitry, programming access, and clock assumptions when those functions are affected.
