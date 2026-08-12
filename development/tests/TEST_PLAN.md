# MCP development test plan

## Purpose

Use the `rc-opamp-mcu` fixture to verify the skill's API-first workflow against a real KiCad 10 schematic. The fixture is a development oracle, not a production circuit and not a runtime resource for the skill.

Start every mutation scenario from a fresh working copy. Preserve the original fixture and record the KiCad CLI artifacts and diff for any failed run.

## Automated baseline

Run the following before testing the MCP:

```bash
./tests/scripts/run-fixture.sh
```

The check must confirm:

- Six physical BOM items: `BT1`, `C1`, `C2`, `R1`, `U1`, `U2`.
- `FILTER_IN`: `R1.2`, `U1.7`.
- `FILTER_NODE`: `C1.1`, `R1.1`, `U2.1`.
- `FILTERED_OUT`: `U2.3`, `U2.4`.
- `GND`: `BT1.2`, `C1.2`, `C2.2`, `U1.4`, `U2.2`.
- `VCC_3V3`: `BT1.1`, `C2.1`, `U1.8`, `U2.5`.
- ERC baseline for KiCad 10.0.5: five `pin_not_connected` errors and twelve `endpoint_off_grid` warnings.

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

### 4. Label mutation

1. Add `FILTER_MONITOR` to the explicit output wire stub using `add_schematic_net_label` anchored to `U2.4`.
2. Re-read the label and export netlist/ERC.
3. Remove the label on the same working copy and re-run the checks.

Acceptance: labels land on the intended connection and removal persists after reload. Record an explained `multiple_net_names` ERC warning if the added label causes one.

## Evidence to retain

For every scenario, keep the working-copy diff plus the exported BOM, S-expression netlist, ERC JSON and a PDF or SVG of the modified sheet. Classify the outcome as `accepted`, `accepted_with_exceptions`, or `blocked`.
