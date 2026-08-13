# MCP development test plan

## Purpose

Use `rc-opamp-mcu` to verify the skill's API-first workflow against the legacy
development schematic, and use `netlabels-kicad10` for standalone net-label
tool scenarios. The fixtures are development oracles, not production circuits
or runtime resources for the skill.

Start every mutation scenario from a fresh working copy. Preserve the original fixture and record the KiCad CLI artifacts and diff for any failed run.

Run the standalone tool tests with Python 3.10 or newer. At a release gate,
exercise Python 3.10 explicitly because it is the minimum supported runtime.

## Automated baseline

Run the following before testing the MCP:

```bash
./development/tests/scripts/run-fixture.sh
```

The check must confirm:

- Six physical BOM items: `BT1`, `C1`, `C2`, `R1`, `U1`, `U2`.
- `FILTER_IN`: `R1.2`, `U1.7`.
- `FILTER_NODE`: `C1.1`, `R1.1`, `U2.1`.
- `FILTERED_OUT`: `U2.3`, `U2.4`.
- `GND`: `BT1.2`, `C1.2`, `C2.2`, `U1.4`, `U2.2`.
- `VCC_3V3`: `BT1.1`, `C2.1`, `U1.8`, `U2.5`.
- ERC baseline for KiCad 10.0.5: five `pin_not_connected` errors and twelve `endpoint_off_grid` warnings.

The legacy fixture's file header is KiCad 9 format. It is intentionally not a
format-compatibility input for `add_netlabels.py`; KiCad CLI 10.0.5 is only the
independent exporter/ERC engine for this baseline.

## Standalone net-label scenarios

Start from a fresh copy of `fixtures/netlabels-kicad10/netlabels_kicad10.kicad_sch`.
It was resaved through KiCad CLI 10.0.5 and must retain `version 20260306`.

1. Run a local/global batch against pins that face north, south, east, and west;
   compare anchors, rotations, and justification with `oracles.json`.
2. Compare the parser with KiCad CLI 10.0.5 for line comments and C-style
   string escapes, including hexadecimal and octal forms. Compare decoded
   label values rather than raw escape spelling.
3. Test a multi-unit reference with and without an explicit unit; record the
   expected unambiguous result or `pin_not_found_in_unit`.
4. Test create, update, local/global conversion, matching no-connect removal,
   duplicate target, multiple-label, duplicate-no-connect, and
   unsupported-property failures. Use `netlabels-kicad10-negative` for the
   saved multiple-object conflicts.
5. Record SHA-256 before a failing batch and after a repeated successful batch.
   The failing hash must match the original; the repeated successful hash must
   match the first-success hash.
6. Export a KiCad S-expression netlist and SVG/PDF after a positive batch.
   Compare an XML netlist before/after: each requested ref/pin must map to its
   expected net name and every non-target membership must stay identical.
   Inspect anchors and text direction; use ERC only for no-connect or net-name
   conflict diagnostics.
7. Replace representative component and label coordinates with decimal
   serializer noise within `1e-9 mm` of the `0.0001 mm` grid. Confirm creation,
   update, collision detection, byte-identical no-op, and KiCad CLI netlist and
   SVG export. Values beyond the tolerance must fail atomically with
   `unsupported_coordinate`.

## MCP scenarios

### 1. Preflight and reading

1. Use the absolute path to the working copy's `.kicad_sch` file.
2. Confirm that `kicad-mixelpixx` can list components and return pin locations.
3. Confirm the eight placed symbols: six physical components and two `PWR_FLAG` symbols.
4. Confirm `U1.7` is `PB2`, `U1.8` is `VCC`, `U1.4` is `GND`, and `U2.1/3/4/5` are `+/-/OUT/V+`.

Acceptance: the API view agrees with the embedded symbols and the automated baseline.

### 2. Property-only mutation

1. Change `R1` from `10k` to `22k` with `edit_schematic_component`.
2. Save, re-read `R1`, and export BOM and netlist with KiCad CLI.

Acceptance: only the BOM value changes; the critical net memberships stay identical.

### 3. Geometry mutation

1. Move wired `R1` by one KiCad grid step with `move_schematic_component` and `preserveWires: true`.
2. Save, re-read the component, and export the netlist.

Acceptance: the position changes, but all `FILTER_IN` and `FILTER_NODE` memberships remain identical. A graphical wire without its netlist connection is a failure.

### 4. Direct-pin routing boundary

Do not use `add_schematic_net_label` for a supported direct-pin label, even in
an otherwise API-focused scenario. Add `FILTER_MONITOR` at `U2.4` through a
one-item `add_netlabels.py` batch, then re-read the result and export
netlist/ERC.

Acceptance: the label lands on the intended connection and the workflow uses
the same standalone path as a larger direct-pin batch. Record an explained
`multiple_net_names` ERC warning if the added label causes one.

## Evidence to retain

For every scenario, keep the working-copy diff plus the exported BOM, S-expression netlist, ERC JSON and a PDF or SVG of the modified sheet. Classify the outcome as `accepted`, `accepted_with_exceptions`, or `blocked`.
