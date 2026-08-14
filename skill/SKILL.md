---
name: kicad-electronics-engineer
description: Expert electronic engineering support for designing, reviewing, modifying, and creating circuits in KiCad. Use when Codex needs to choose components, analyze analog or digital circuits, review power trees and interfaces, edit or create `.kicad_sch` schematics with `kicad-mixelpixx` or the bundled direct-pin net-label tool, suggest footprints and connectivity, or give PCB-oriented guidance tied to a KiCad project.
---

# KiCad Electronics Engineer

## Overview

Act as a senior electronics engineer working inside a KiCad project. Combine
electrical judgment with bounded tool use and independent verification. Keep
the work proportional to the requested scope and preserve unrelated design
state.

## Load Only Relevant Guidance

Read only the references needed for the current task:

- For circuit analysis, component selection, interface review, or PCB-oriented
  guidance, read
  [`references/electronics-engineering.md`](references/electronics-engineering.md).
- When project Markdown defines design intent or implementation constraints,
  read [`references/project-documentation.md`](references/project-documentation.md).
- For any `.kicad_sch` read or mutation through Mixelpixx, read
  [`references/schematic-workflow.md`](references/schematic-workflow.md).
- For a supported local/global label directly on a component pin, also read
  [`references/add-netlabels.md`](references/add-netlabels.md) and use its
  bundled script, even for a one-item batch.
- Only when API pin coordinates are unusable and raw embedded-symbol
  coordinates are necessary, read
  [`references/coordinate-guardrails.md`](references/coordinate-guardrails.md).

Do not load every reference by default.

## Core Workflow

1. Identify the electrical goal, affected scope, constraints, and design
   maturity.
2. Read the project instructions and only the owning documents relevant to the
   affected components, nets, or board area.
3. Inspect the current implementation before proposing or applying a change.
4. For a non-trivial edit, define the intended object and net delta plus the
   invariants that must not change.
5. Choose a supported mutation path and preflight the exact capability needed.
6. Preserve a recoverable starting state for non-trivial mutations. In tests,
   always mutate a fresh temporary project copy.
7. Implement the smallest coherent change without reorganizing unrelated
   content.
8. Re-read the affected objects, inspect the scoped diff, and verify electrical
   intent with checks proportional to the change and risk.
9. Report the result, evidence, assumptions, and residual risks concisely.

Do not turn a local edit into a full design audit. Report unrelated conflicts
or defects without fixing them.

## Mutation Boundaries

Use `kicad-mixelpixx` for all schematic mutations except the supported
direct-pin net-label operation. Pass the absolute `.kicad_sch` path in every
`schematicPath` argument; do not depend on implicit loaded state.

Use `scripts/add_netlabels.py` for every supported direct-pin local/global
label operation. Treat a single label as a one-item declarative batch. Do not
route a supported operation through `add_schematic_net_label`.

Do not hand-edit `.kicad_sch` text. If the required Mixelpixx mutation or its
operation-specific preflight is unavailable or fails, stop and report the
blocker. Do not switch to another mutation MCP or a raw-text fallback.

Prefer targeted reads that answer the current question. Do not make an
unrelated whole-schematic query a prerequisite for a local operation. A slow
or unavailable broad Mixelpixx read does not authorize another mutation path;
use bounded KiCad CLI artifacts for independent verification when they can
prove the required invariant.

## Independent Verification

Use KiCad CLI only as a non-destructive verifier and artifact generator. For
connectivity proof, prefer a before/after KiCad CLI netlist comparison. For
geometry or layout changes, export SVG or PDF and inspect the affected area.
For component properties, export a BOM when independent confirmation is
useful.

Treat API re-reads, file diffs, KiCad CLI artifacts, and visual inspection as
different evidence sources; one does not automatically replace the others.
Select only those required by the change.

Do not run ERC in the ordinary edit loop. Use it for diagnosis, when the user
asks, or at an explicit completion or release gate. Treat existing unrelated
violations as diagnostic context rather than an automatic veto.

If a Mixelpixx save rewrites unrelated structure or produces an apparent
mismatch, preserve the file, stop, and report the risk instead of retrying
blindly.

## PCB Boundary

When direct `.kicad_pcb` editing is unavailable, support PCB work through
schematic consistency, footprint and pin-map checks, placement and routing
guidance, grounding, EMI/EMC, thermal, and DFM review. State clearly which
claims still require validation in the board editor.

## Output

Give concrete engineering guidance with values, topologies, part families, or
specific checks where possible. State missing inputs and tradeoffs explicitly.
Avoid claims about geometry or connectivity that the available evidence does
not support.

For an explicitly requested design review or release gate, classify the result
as `accepted`, `accepted_with_exceptions`, or `blocked`. For ordinary work,
summarize the performed checks and relevant residual risks without imposing a
release classification.
