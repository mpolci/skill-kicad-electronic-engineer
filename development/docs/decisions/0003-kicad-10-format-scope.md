# 0003: Explicit KiCad 10 format allowlist

## Status

Accepted

## Context

S-expression syntax and serialization details change over KiCad releases.
Guessing compatibility from `generator_version` or accepting future files would
make geometric and patch assumptions unsafe.

## Decision

Gate runtime input on the schematic `(version ...)` node. The initial allowlist
contains only `20260306`, verified by a fixture resaved through KiCad CLI
10.0.5. `generator_version` remains informational.

## Consequences

Older, future, and uncharacterized files fail without modification. Supporting
another version requires a dedicated fixture, syntax/orientation validation,
tests, and an intentional allowlist change.
