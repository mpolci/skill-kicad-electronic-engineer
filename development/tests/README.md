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
- `test_skill_structure.py`: deterministic progressive-disclosure checks that
  keep the core skill concise, require every runtime reference to be linked
  directly, and preserve the general mutation and verification boundaries.
- `scripts/run_mixelpixx_smoke.py` and `test_mixelpixx_smoke.py`: a bounded
  stdio MCP client plus direct capability checks on fresh fixture copies. The
  runner separates targeted read/mutation failures, artifact invariants, and
  the optional broad-net responsiveness probe.
- `behavioral/manifest.json`, `scripts/run_behavioral_eval.py`, and
  `test_behavioral_eval.py`: two fresh, isolated Codex sessions for different
  operation classes. The runner grades KiCad CLI artifacts and prohibited
  mutation fallbacks rather than a prescribed sequence of reads.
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

Run the suite with the system `python3`.

The suite copies its KiCad 10 fixture into a temporary directory before every
mutation. It requires the same `KICAD_CLI` location for its independent
netlist/SVG checks.

Generated artifacts retained for diagnosis belong in `tests/artifacts/`, which is ignored by Git.

## Direct Mixelpixx capability smoke test

Run the environment-only check first:

```bash
python3 development/tests/scripts/run_mixelpixx_smoke.py --preflight-only
```

Then run the bounded direct test:

```bash
python3 development/tests/scripts/run_mixelpixx_smoke.py
```

The runner uses the installed `kicad-mcp-mixelpixx` by default, copies fixtures
to a temporary directory, and verifies a property edit plus a generic component
insertion through KiCad CLI BOM and netlist exports. Targeted MCP operations
are required. `list_schematic_nets` is timed separately and reported as
responsive, timeout, or error without changing the required-capability result.

## General behavioral evaluation

Run the deterministic runner checks and environment preflight before spending
an agent session:

```bash
python3 -m unittest -v development.tests.test_behavioral_eval
python3 development/tests/scripts/run_behavioral_eval.py --preflight-only
```

Then run the two fresh sessions:

```bash
python3 development/tests/scripts/run_behavioral_eval.py
```

The evaluator copies each fixture, the current skill, and only the Codex auth
file into temporary isolated state. It does not read the user's Codex config.
The property scenario has a two-tool MCP allowlist; the direct-pin-label
scenario starts no MCP server because its approved mutation and verification
paths are the bundled script and KiCad CLI. Each session has a five-minute
default limit. The property scenario accepts only the requested BOM value
change with identical net membership. The direct-pin-label scenario requires
the requested pin net, unchanged non-target memberships and BOM, and a KiCad
CLI SVG containing the label. Both reject raw schematic mutation and mutation
outside the skill's approved boundary, but do not require a particular order
of valid reads.

Retained JSONL, stderr, final messages, before/after schematics, BOMs, netlists,
SVGs, and `summary.json` are written under the ignored
`development/tests/artifacts/behavioral-general-*` path. Exit classifications
separate `eval_setup_error`, `tool_capability_failure`,
`artifact_invariant_failure`, `agent_behavior_failure`, and runner errors.
