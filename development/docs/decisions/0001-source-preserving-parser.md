# 0001: Source-preserving S-expression parser

## Status

Accepted

## Context

KiCad schematic files include formatting, comments, unknown nodes, and numeric
spelling that a full reserializer can rewrite outside a requested net-label
change.

## Decision

Use a standard-library lexer and concrete syntax tree that retain source
offsets. Build semantic indexes from that tree and apply validated patches only
to changed label/no-connect nodes or one insertion point.

## Consequences

Unrelated UTF-8 source ranges remain unchanged and diffs stay local. The parser
supports only the structural subset needed by this tool and rejects malformed or
unsupported inputs rather than attempting recovery.
