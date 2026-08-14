# 0005: Progressive, capability-oriented skill workflow

## Status

Accepted

## Context

A real test-point synchronization exercise caused one component-specific task
to become a normative runtime workflow. It also made a broad
`list_schematic_nets` call a practical completion dependency. Direct
observation on a 100-component schematic showed that the operation repeatedly
rescanned the full design and did not return within roughly 45 seconds, while
targeted Mixelpixx component insertion and re-read operations succeeded.

The resulting instructions and evaluator consumed substantial context and
proved compliance with one recipe rather than general engineering usefulness.

## Decision

Keep `SKILL.md` as a concise core workflow and direct router to task-specific
references. Load schematic, coordinate, project-documentation, direct-label,
and electronics-review details only when the task needs them.

Treat each Mixelpixx operation as a separate capability. Preflight the exact
read or mutation needed for the task. Keep Mixelpixx as the schematic mutation
backend outside the standalone direct-pin label scope, and retain the
prohibition on raw schematic text editing or substitute mutation tools.

Use bounded KiCad CLI artifacts as independent verification. Prefer a
before/after KiCad CLI netlist comparison for final connectivity proof. Do not
make `list_schematic_nets` a completion gate on a non-trivial schematic unless
its responsiveness was established separately.

Do not add component-type-specific workflows or a universal transaction helper
without an independently reproduced general requirement. Behavioral
evaluations grade final artifact invariants, scoped changes, and forbidden
fallbacks rather than one exact valid tool sequence.

## Consequences

The skill loads less context and retains freedom for different engineering
tasks while preserving strict mutation boundaries. A failure in one broad
Mixelpixx read no longer discredits unrelated capabilities or blocks bounded
independent verification. More elaborate staging and component-specific
recipes remain available in development history but are not runtime policy.
