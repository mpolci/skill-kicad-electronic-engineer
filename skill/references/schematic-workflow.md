# Schematic workflow

Use this guidance for `.kicad_sch` reads and mutations through
`kicad-mixelpixx`.

## Targeted preflight

Pass the absolute schematic path in every `schematicPath` argument. Preflight
the capability needed for the requested operation:

- For property-only edits, confirm the target component and current value.
- For symbol creation or replacement, confirm that the symbol resolves and
  that the instantiated pin set is correct.
- For moves and wires, confirm the target pins and usable absolute pin
  coordinates.
- For a supported direct-pin label, use `add_netlabels.py` and its exact pin
  resolution rather than repeated API label calls.
- For labels on dense symbols, verify pin distribution by side.

Prefer `list_schematic_components`, `get_schematic_component`, and
`get_schematic_pin_locations` for focused inspection. Use
`edit_schematic_component` for properties, `move_schematic_component` with
`preserveWires: true` for wired symbols, and `add_schematic_wire` with pin
snapping for new connections.

Treat every server operation as a separate capability. Do not call a broad
whole-schematic operation merely to demonstrate that the server is available.
If an optional broad read is slow or fails but targeted preflight succeeded,
continue only when a bounded independent artifact can prove the required final
invariant. A mutation or required targeted-preflight failure remains blocking.

## Authority and coordinates

When the API view and schematic implementation disagree, use the instantiated
symbol and its embedded definition to interpret the current artifact, but do
not let implementation details override canonical project documents. Compare
embedded pin numbers with the placed component pin set before saving.

Prefer absolute pin coordinates from `get_schematic_pin_locations`. If they are
missing or unusable, stop unless the task can safely use the embedded-symbol
fallback documented directly from `SKILL.md` in `coordinate-guardrails.md`.

## Mutation and re-read

For a new circuit or topology-level change, define block boundaries, connector
pinout, net names, grounding, voltage domains, expected delta, and targeted
verification before editing. For a local change, skip architecture work that
does not affect the request.

Use simple provisional placement and do not reorganize the surrounding sheet
unless requested. Keep new or changed objects free of unintended overlaps.

After each mutation, re-read the affected objects when that evidence is
available and useful. Verify pin sets after symbol creation or replacement and
attachment after a wire or label edit. Inspect the scoped file diff for
unrelated rewrites. Do not run coordinate-specific checks for property-only
changes.

## KiCad CLI verification

Use KiCad CLI independently of the mutation backend. In this environment the
default path is:

```text
/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
```

Put generated artifacts in a temporary directory unless the user requests
retention. Do not use `sch upgrade` or
`pcb drc --refill-zones --save-board` during verification.

| Change | Independent check | Acceptance rule |
| --- | --- | --- |
| Geometry, labels, or layout | `sch export pdf` or `sch export svg` | Changed objects are readable, attached, and free of unintended overlaps |
| Connectivity | Before/after `sch export netlist` | Expected local membership changes; non-target membership stays stable |
| Component properties | `sch export bom` | Requested value, footprint, fields, DNP, and variant state are represented |
| Schematic synchronized to a PCB | `pcb drc --schematic-parity` and, when appropriate, `pcb drc` | Board consistency matches the agreed task scope |

Do not depend on `list_schematic_nets` as a completion gate for a non-trivial
schematic unless its responsiveness was established in preflight. A KiCad CLI
netlist comparison is the preferred bounded proof of final connectivity.

Run `sch erc --format json` only for diagnosis, on request, or at an explicit
completion/release gate. Use `--exit-code-violations` only for an agreed gate.
