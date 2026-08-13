# Standalone net-label tool design

## Scope

`skill/scripts/add_netlabels.py` provides a narrow declarative operation for
local and global labels anchored to component pin endpoints. It is independent
of `kicad-mixelpixx`, KiCad GUI state, project files, and third-party Python
packages. Its runtime baseline is Python 3.10. Compatibility is deliberately
limited to the KiCad 10 schematic format versions that are explicitly
represented in the tool allowlist.

## Data flow

1. The command layer reads an inline JSON batch or an `@file` batch and
   normalizes every operation into an immutable request.
2. A UTF-8 byte snapshot is decoded without universal-newline translation. The
   lexer decodes KiCad's C-style string escapes, including hexadecimal and
   octal forms, while the concrete syntax tree retains character offsets into
   the original source and leaves unknown nodes uninterpreted.
3. The semantic index locates root-sheet components, embedded symbol
   definitions, labels, and no-connect markers. Pin endpoint coordinates use
   integer units of 0.0001 mm.
4. The planner resolves every request, detects all independent batch errors,
   finds exact-anchor conflicts, and decides whether each target is unchanged,
   created, updated, converted, or removes a no-connect marker.
5. The patch builder rewrites only involved nodes or inserts new label nodes.
   Patches are checked for overlap and applied from high offsets to low offsets.
6. The resulting text is parsed and semantically verified in memory. Only then
   does the commit layer prepare and flush a same-directory temporary file,
   compare source and temporary identity/hash immediately before commit, and
   atomically replace the source.

## Invariants

- No write occurs until all requests have been validated and the whole result
  has passed a second parse and semantic verification.
- Unmodified source ranges remain byte-equivalent after UTF-8 re-encoding.
- Semantic string comparisons use decoded KiCad values rather than raw escape
  spelling; new text is escaped without changing the requested value.
- Coordinate input uses finite ASCII decimal syntax. A spelling within
  `1e-9 mm` of the `0.0001 mm` grid is canonicalized once to the nearest grid
  integer so serializer noise is accepted. Equality comparisons, rotations,
  and transformations after parsing remain exact; no geometric tolerance is
  used.
- The label anchor must equal the resolved endpoint exactly.
- Existing labels retain their UUID and non-orientation data. A global label
  carrying a non-default property is not converted to local because that would
  discard information.
- A successful no-op has no patch, write, or UUID generation.
- Local labels precede global labels and each type is ordered by UUID, matching
  the order retained by the characterized KiCad 10 save.
- A cleanup failure cannot mask the transaction error. An undeletable
  temporary is restricted to mode `000` when possible and never reported as a
  successful commit.

## Geometry

The parser reads local pin endpoints from embedded symbol definitions. It
converts library +Y-up coordinates to schematic +Y-down, applies one supported
mirror axis, an orthogonal instance rotation, and the instance translation.
The pin's external direction is the inverse of its stored direction toward the
symbol. It maps deterministically to KiCad text orientation and justification.

## Boundaries

The parser is not a general KiCad editor. It does not resolve net topology,
hierarchical instance paths, arbitrary transforms, unsupported label kinds, or
collision geometry. Atomic replacement detects a changed source immediately
before replacement but cannot provide a lock shared with KiCad.
