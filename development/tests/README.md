# Development tests

This directory is deliberately outside the skill runtime surface. It provides
repeatable fixtures, independent KiCad CLI checks, and test oracles for
developing and validating [`skill/SKILL.md`](../../skill/SKILL.md).

## Contents

- `fixtures/rc-opamp-mcu/`: immutable legacy KiCad 9 schematic, exported and
  checked with KiCad CLI 10.0.5 to retain the existing API-workflow baseline.
- `fixtures/netlabels-kicad10/`: KiCad 10.0.5-resaved fixture for the standalone
  pin net-label tool. Its header is `version 20260306`; the fixture contains
  saved local/global labels on cardinal, rotated, and mirrored pins, plus a
  multi-unit part, a no-connect marker, and a snapped wire. `oracles.json`
  records the format/save provenance and the expected reference, pin, outward
  direction, label type, anchor, angle, and justification for the saved label
  matrix.
- `fixtures/netlabels-kicad10-negative/`: KiCad 10 fixture with deliberate
  multiple labels and duplicate no-connect markers for atomic failure tests.
- `scripts/run-fixture.sh`: exports BOM, netlists and ERC to a temporary directory, then runs the invariant checks.
- `scripts/check_fixture.py`: dependency-free oracle for the expected component, net and ERC baseline.
- `test_add_netlabels.py`: standard-library unit and end-to-end tests for
  parsing, KiCad C-style string escapes (including hexadecimal and octal),
  comment compatibility, geometry, batches, patching, source-preserving
  atomicity (permissions, xattrs, symlink rejection), idempotence, and KiCad
  CLI netlist/SVG/ERC verification.
- `TEST_PLAN.md`: manual API and standalone-tool scenarios that complement the
  automated checks.

## Run the automated baseline

```bash
./development/tests/scripts/run-fixture.sh
```

Set `KICAD_CLI` when `kicad-cli` is installed somewhere other than the macOS default:

```bash
KICAD_CLI=/path/to/kicad-cli ./development/tests/scripts/run-fixture.sh
```

The runner copies the fixture to a temporary directory and never writes generated files into `tests/fixtures/`. It expects the KiCad 10.0.5 baseline: six physical BOM items, five critical nets and 17 known ERC findings (five `pin_not_connected`, twelve `endpoint_off_grid`).

Run the standalone net-label suite separately:

```bash
python3 -m unittest discover -s development/tests -p 'test_*.py' -v
```

Use Python 3.10 or newer. Release validation must include Python 3.10, the
minimum supported runtime, as well as the current development interpreter.

The suite copies its KiCad 10 fixture into a temporary directory before every
mutation. It requires the same `KICAD_CLI` location for its independent
netlist/SVG checks.

Generated artifacts retained for diagnosis belong in `tests/artifacts/`, which is ignored by Git.
