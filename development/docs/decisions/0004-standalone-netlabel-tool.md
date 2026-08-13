# 0004: Standalone tool for pin net labels

## Status

Accepted

## Context

Adding many direct pin labels via schematic RPC requires repeated calls and
repeated geometry/output interpretation, while the operation has a small,
stable, declarative contract.

## Decision

Provide a Python standard-library script for this narrow operation. Keep
`kicad-mixelpixx` as the default API for all other schematic mutations.

## Consequences

Agents can express a net-label batch in one invocation without starting KiCad.
The script has intentionally strict compatibility and does not become a general
replacement for the schematic API.
