# Development tests

This directory is deliberately outside the skill runtime surface. It provides a repeatable KiCad project for developing and validating the instructions in [`skill/SKILL.md`](../../skill/SKILL.md).

## Contents

- `fixtures/rc-opamp-mcu/`: immutable KiCad 10 fixture.
- `scripts/run-fixture.sh`: exports BOM, netlists and ERC to a temporary directory, then runs the invariant checks.
- `scripts/check_fixture.py`: dependency-free oracle for the expected component, net and ERC baseline.
- `TEST_PLAN.md`: manual MCP scenarios that complement the automated CLI check.

## Run the automated baseline

```bash
./tests/scripts/run-fixture.sh
```

Set `KICAD_CLI` when `kicad-cli` is installed somewhere other than the macOS default:

```bash
KICAD_CLI=/path/to/kicad-cli ./tests/scripts/run-fixture.sh
```

The runner copies the fixture to a temporary directory and never writes generated files into `tests/fixtures/`. It expects the KiCad 10.0.5 baseline: six physical BOM items, five critical nets and 17 known ERC findings (five `pin_not_connected`, twelve `endpoint_off_grid`).

Generated artifacts retained for diagnosis belong in `tests/artifacts/`, which is ignored by Git.
