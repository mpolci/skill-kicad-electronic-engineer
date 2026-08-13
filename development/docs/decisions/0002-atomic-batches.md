# 0002: Atomic all-or-nothing batches

## Status

Accepted

## Context

An AI caller commonly requests many labels at once. Partial changes from a
late resolution, parsing, or write failure would leave a schematic in an
ambiguous intermediate state.

## Decision

Validate, resolve, plan, patch, and reparse the entire batch in memory. Commit
only through a flushed same-directory temporary file and `os.replace`, after a
pre-commit identity and SHA-256 comparison with the source snapshot.

## Consequences

Failures before replacement preserve the original file and successful writes
are atomic on the target filesystem. This is not a shared lock, so callers must
avoid concurrent KiCad saves.
