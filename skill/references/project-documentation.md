# Project documentation and source of truth

Follow project instructions when they define source-of-truth conventions.
Otherwise match documents by purpose and project scope, not only by exact
filename.

| Document | Owned information |
| --- | --- |
| `bom*.md` | Component identity, value, manufacturer and part number, package or footprint, quantity, variants, DNP state, and sourcing-critical notes |
| `netlist*.md` | Intended connectivity, net names, pin assignments, direction, voltage domains, interfaces, and power connections |
| `pcb_design_rules*.md` | Stackup, placement, routing, sizing, clearances, grounding, EMI/EMC, thermal, mechanical, and manufacturing constraints |
| `overview*.md` | Scope, architecture, functional goals, major decisions, variants, and system constraints |
| `validations*.md` | Calculations, simulations, measurements, test evidence, pass/fail status, exceptions, and unresolved validation work |

Keep each fact in its owning document. Avoid duplication when a cross-reference
is sufficient. Repeat information only when implementation or validation would
otherwise be ambiguous, and identify the owner.

When reviewing or editing a `netlist*.md`, account for every component in the
applicable `bom*.md`. Document each connection or explicitly mark the component
as unconnected, non-electrical, or not fitted.

Read only the owning documents needed for the requested scope. If an owning
document and KiCad disagree, apply any project-defined precedence. If
precedence is unclear and resolution would materially change the design, report
the exact conflict and ask for a decision. Report out-of-scope conflicts
without fixing them.

Update an owning document only when the requested change intentionally changes
design intent and the project workflow requires synchronization. Do not create
missing documentation unless requested or required. Never edit a document
merely to rationalize an existing KiCad mismatch.
