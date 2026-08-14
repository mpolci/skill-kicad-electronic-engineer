# Direct pin net labels

Use `scripts/add_netlabels.py` to declaratively add or reconcile local or
global net labels directly on pins in a KiCad 10 schematic. Read this reference
before using that script. Use it for every supported direct-pin operation,
including a single label represented as a one-item batch.

## Command

```text
python3 /absolute/path/to/add_netlabels.py SCHEMATIC.kicad_sch BATCH_SOURCE
```

The tool runs with the system `python3` and uses only the standard library.

`BATCH_SOURCE` is either an inline JSON array (the argument starts with `[`) or
the path to a JSON file prefixed with `@`:

```text
add_netlabels.py /abs/board.kicad_sch '[ ["U1","4","GND"], ["U1","7","PWM_OUT"] ]'
add_netlabels.py /abs/board.kicad_sch @/abs/netlabels.json
```

Each operation has one of these exact forms:

```json
["U1", "4", "GND"]
["U1", "4", "GND", 2]
["J1", "1", "VBUS", "g"]
["J1", "1", "VBUS", "g", 2]
```

`ref`, `pin`, and `name` are non-empty UTF-8 strings without control
characters or Unicode surrogates; retain the pin number as a string. An
optional positive integer selects a symbol unit. The only explicit label-type
marker is `"g"` for global; local is the default. `/NAME` is normalized to
`NAME`, while hierarchical names such as `/sheet/NAME` are rejected.

## Behaviour

The input describes final state. On an exact pin endpoint the tool creates a
label, updates an existing local/global label, or converts it to the requested
type. It preserves a reusable label UUID and existing non-orientation styling.
New global labels use the KiCad `passive` shape. A matching `no_connect` marker
is removed in the same transaction.

The tool derives a cardinal label orientation and justification that extends
away from the symbol body. Running the same successful batch again changes no
bytes and creates no UUIDs.

Coordinates use exact integer units of `0.0001 mm` internally. On input, the
parser accepts only finite ASCII decimals and canonicalizes a value to that
grid only when it is within `1e-9 mm`; this accommodates serializer artifacts
such as `528.3199999999999` without accepting genuinely off-grid geometry.
This tolerance is confined to parsing: all later coordinate comparisons and
transformations are exact, and unrelated source tokens are not normalized.

The entire batch is validated and planned before writing; independent input and
target errors are returned together. A failed batch leaves the source
unchanged. Only a regular, non-symlink source is accepted. Successful writes
prepare and flush a same-directory temporary file, preserve permissions and
available platform metadata (including macOS ACL/xattr), then perform an atomic
replacement after final identity/hash checks of both the source and prepared
replacement. This reduces races but is not a shared lock or compare-and-swap
primitive: do not run it while KiCad or another process can save the same
schematic.

The transaction holds the original parent-directory descriptor while preparing,
cleaning up, and replacing its temporary file. If that directory is renamed or
replaced before commit, the command returns `source_changed`, leaves the source
untouched, and removes its temporary file from the original directory.
Cleanup failures never replace the command's stable JSON error. If filesystem
permissions forbid deletion even after a retry, the source remains untouched
and the temporary residue is restricted to mode `000` where the platform
allows it; remove that residue after correcting the directory permissions.

`stdout` is exactly one compact JSON object. Successful examples:

```json
{"ok":true,"changed":3,"unchanged":1,"removed_nc":1}
{"ok":true,"changed":0,"unchanged":4,"removed_nc":0}
```

Errors return a non-zero exit status, preserve the original file, and contain a
stable `code`; target errors also carry `i`, `ref`, and `pin`.

## Important error codes

- Input: `invalid_arguments`, `invalid_batch_source`, `invalid_batch_json`, `batch_not_array`,
  `invalid_operation`, `invalid_name`, `hierarchical_net_name_unsupported`.
- File and format: `schematic_not_found`, `invalid_utf8`,
  `unbalanced_parentheses`, `unterminated_string`, `invalid_escape`,
  `invalid_token`, `expected_list`, `trailing_document_content`,
  `unsupported_document_root`, `missing_format_version`,
  `unsupported_format_version`, `source_read_failed`, `source_changed`,
  `symlink_unsupported`, `unsupported_source_type`,
  `metadata_preservation_failed`, `write_failed`.
- Resolution: `component_not_found`, `pin_not_found`,
  `pin_not_found_in_unit`, `ambiguous_component`, `ambiguous_pin`,
  `ambiguous_symbol_definition`, `missing_lib_symbols`,
  `missing_symbol_definition`, `symbol_inheritance_cycle`,
  `hierarchical_instance_unsupported`, `unsupported_coordinate`,
  `unsupported_symbol_geometry`.
- Existing objects: `duplicate_target`, `multiple_labels_at_pin`,
  `unsupported_label_at_pin`, `multiple_no_connects_at_pin`,
  `unsupported_label_features`.
- Internal integrity failures (the source is still unchanged):
  `invalid_s_expression`, `overlapping_patches`, and
  `post_patch_verification_failed`.

## Limits and follow-up checks

Only embedded-symbol root schematics written in the tested KiCad 10 format
`20260306` are supported. Components in hierarchical instance paths, other
label types, unsupported geometry, future or older file formats, and lossy
global-to-local conversions are rejected.

The source lexer follows observed KiCad 10 behavior: `#` starts a comment only
when it is the first non-whitespace character on a line; `#|...|#` is not a
block-comment syntax. KiCad CLI 10.0.5 decodes C-style string escapes,
including hexadecimal and octal escapes. The tool compares decoded values, not
their raw source spelling, and escapes requested literal backslashes when it
writes a label; for example, a raw KiCad `\x41` escape represents `A`, not four
literal characters.

The tool does not inspect wire connectivity or existing net names, enforce the
connection grid, avoid graphic collisions, move objects, or run ERC. After a
geometric or connectivity-relevant batch, independently export a netlist and
SVG/PDF with KiCad CLI and inspect the affected area. Resolve `kicad-cli` from
`PATH`; on a standard macOS KiCad application install, also check
`/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli` before reporting that
the verifier is unavailable.
