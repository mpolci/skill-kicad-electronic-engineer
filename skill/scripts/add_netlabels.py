#!/usr/bin/env python3
"""Add or reconcile KiCad 10 net labels on component pin endpoints.

The tool intentionally uses only the Python standard library.  It parses the
source as a concrete S-expression tree with source offsets, plans an entire
batch before making any changes, and applies narrow textual patches atomically.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import sys
import unicodedata
import uuid
if sys.platform == "darwin":
    import ctypes
from dataclasses import dataclass
from decimal import Decimal, DecimalException, ROUND_HALF_EVEN, localcontext
from pathlib import Path
from typing import Callable, Iterable, Sequence


SUPPORTED_FORMAT_VERSIONS = {"20260306"}
COORDINATE_SCALE = 10_000
COORDINATE_PARSE_TOLERANCE_MM = Decimal("0.000000001")
CARDINAL_ANGLES = {0, 90, 180, 270}


class ToolError(Exception):
    """A stable, machine-readable failure."""

    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message or code
        super().__init__(self.message)


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    start: int
    end: int


@dataclass
class Node:
    items: list[Token | "Node"]
    start: int
    end: int

    @property
    def head(self) -> str | None:
        if self.items and isinstance(self.items[0], Token) and self.items[0].kind == "atom":
            return self.items[0].value
        return None

    def children(self, head: str | None = None) -> list["Node"]:
        nodes = [item for item in self.items if isinstance(item, Node)]
        return [node for node in nodes if node.head == head] if head else nodes

    def child(self, head: str) -> "Node" | None:
        return next(iter(self.children(head)), None)

    def scalar_values(self) -> list[str]:
        return [item.value for item in self.items if isinstance(item, Token)]


def lex(text: str) -> list[Token]:
    """Lex KiCad's quoted atoms while retaining source offsets."""

    tokens: list[Token] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if char == "#":
            line_start = text.rfind("\n", 0, index) + 1
            if text[line_start:index].strip():
                raise ToolError("invalid_token")
            newline = text.find("\n", index)
            index = length if newline < 0 else newline + 1
            continue
        if char == "(":
            tokens.append(Token("lparen", char, index, index + 1))
            index += 1
            continue
        if char == ")":
            tokens.append(Token("rparen", char, index, index + 1))
            index += 1
            continue
        if char == '"':
            start = index
            index += 1
            value = bytearray()
            while index < length:
                char = text[index]
                if char == '"':
                    index += 1
                    try:
                        decoded = value.decode("utf-8")
                    except UnicodeDecodeError as error:
                        raise ToolError("invalid_escape") from error
                    tokens.append(Token("string", decoded, start, index))
                    break
                if char == "\\":
                    if index + 1 >= length:
                        raise ToolError("invalid_escape")
                    escaped = text[index + 1]
                    escapes = {
                        '"': ord('"'),
                        "\\": ord("\\"),
                        "a": 0x07,
                        "b": 0x08,
                        "f": 0x0C,
                        "n": 0x0A,
                        "r": 0x0D,
                        "t": 0x09,
                        "v": 0x0B,
                    }
                    if escaped in escapes:
                        value.append(escapes[escaped])
                        index += 2
                    elif escaped == "x":
                        cursor = index + 2
                        while cursor < length and cursor < index + 4 and text[cursor] in "0123456789abcdefABCDEF":
                            cursor += 1
                        digits = text[index + 2:cursor]
                        # KiCad follows the C escape rule here: ``\\x`` with
                        # no following hex digit consumes the backslash and
                        # leaves a literal ``x``.
                        value.append(int(digits, 16) if digits else ord("x"))
                        index = cursor
                    elif escaped in "01234567":
                        cursor = index + 2
                        while cursor < length and cursor < index + 4 and text[cursor] in "01234567":
                            cursor += 1
                        value.append(int(text[index + 1:cursor], 8) & 0xFF)
                        index = cursor
                    else:
                        value.extend(("\\" + escaped).encode("utf-8"))
                        index += 2
                    continue
                value.extend(char.encode("utf-8"))
                index += 1
            else:
                raise ToolError("unterminated_string")
            continue
        start = index
        while index < length and not text[index].isspace() and text[index] not in "();\"":
            index += 1
        if start == index:
            raise ToolError("invalid_token")
        tokens.append(Token("atom", text[start:index], start, index))
    return tokens


def parse(text: str) -> Node:
    tokens = lex(text)
    cursor = 0

    def parse_list() -> Node:
        nonlocal cursor
        if cursor >= len(tokens) or tokens[cursor].kind != "lparen":
            raise ToolError("expected_list")
        start = tokens[cursor].start
        cursor += 1
        items: list[Token | Node] = []
        while cursor < len(tokens) and tokens[cursor].kind != "rparen":
            if tokens[cursor].kind == "lparen":
                items.append(parse_list())
            else:
                items.append(tokens[cursor])
                cursor += 1
        if cursor >= len(tokens):
            raise ToolError("unbalanced_parentheses")
        end = tokens[cursor].end
        cursor += 1
        return Node(items, start, end)

    root = parse_list()
    if cursor != len(tokens):
        raise ToolError("trailing_document_content")
    if root.head != "kicad_sch":
        raise ToolError("unsupported_document_root")
    if any(isinstance(item, Token) for item in root.items[1:]):
        raise ToolError("invalid_s_expression")
    return root


def node_token(node: Node, index: int) -> Token | None:
    if index >= len(node.items):
        return None
    item = node.items[index]
    return item if isinstance(item, Token) else None


def node_value(node: Node, index: int, code: str = "invalid_s_expression") -> str:
    token = node_token(node, index)
    if token is None:
        raise ToolError(code)
    return token.value


def parse_coordinate(value: str) -> int:
    if not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", value):
        raise ToolError("unsupported_coordinate")
    try:
        # Decimal keeps the source spelling exact.  Extra precision is allowed
        # only to absorb serializer noise near the 0.0001 mm internal grid.
        with localcontext() as context:
            context.prec = max(28, len(value) + len(str(COORDINATE_SCALE)) + 2)
            coordinate = Decimal(value)
            scaled = coordinate * COORDINATE_SCALE
            nearest = scaled.to_integral_value(rounding=ROUND_HALF_EVEN)
            distance_mm = abs(scaled - nearest) / COORDINATE_SCALE
            if distance_mm > COORDINATE_PARSE_TOLERANCE_MM:
                raise ToolError("unsupported_coordinate")
            return int(nearest)
    except (DecimalException, ValueError, OverflowError) as error:
        raise ToolError("unsupported_coordinate") from error


def format_coordinate(value: int) -> str:
    sign = "-" if value < 0 else ""
    value = abs(value)
    whole, fraction = divmod(value, COORDINATE_SCALE)
    if not fraction:
        return f"{sign}{whole}"
    return f"{sign}{whole}.{fraction:04d}".rstrip("0")


def parse_cardinal(value: str) -> int:
    try:
        angle = int(value)
    except ValueError as error:
        raise ToolError("unsupported_symbol_geometry") from error
    if angle not in CARDINAL_ANGLES:
        raise ToolError("unsupported_symbol_geometry")
    return angle


def parse_at(node: Node, *, geometry: bool = False) -> tuple[int, int, int]:
    if node.head != "at":
        raise ToolError("invalid_s_expression")
    values = node.scalar_values()
    if len(values) not in (3, 4):
        raise ToolError("invalid_s_expression")
    x = parse_coordinate(values[1])
    y = parse_coordinate(values[2])
    angle = parse_cardinal(values[3]) if len(values) == 4 else 0
    if geometry and angle not in CARDINAL_ANGLES:
        raise ToolError("unsupported_symbol_geometry")
    return x, y, angle


def escaped(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def quoted(value: str) -> str:
    return f'"{escaped(value)}"'


@dataclass(frozen=True)
class Request:
    index: int
    reference: str
    pin: str
    name: str
    label_type: str
    unit: int | None


def request_error(index: int, code: str, reference: str | None = None, pin: str | None = None) -> dict[str, object]:
    result: dict[str, object] = {"i": index}
    if reference is not None:
        result["ref"] = reference
    if pin is not None:
        result["pin"] = pin
    result["code"] = code
    return result


def is_safe_input_text(value: str) -> bool:
    """Reject values KiCad cannot represent safely in a command-line batch."""

    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return all(unicodedata.category(character) not in {"Cc", "Cs"} for character in value)


def normalize_batch(value: object) -> tuple[list[Request], list[dict[str, object]]]:
    if not isinstance(value, list):
        return [], [{"code": "batch_not_array"}]
    requests: list[Request] = []
    errors: list[dict[str, object]] = []
    for index, operation in enumerate(value):
        reference: str | None = None
        pin: str | None = None
        if not isinstance(operation, list) or len(operation) not in (3, 4, 5):
            errors.append(request_error(index, "invalid_operation"))
            continue
        if not all(isinstance(field, str) for field in operation[:3]):
            errors.append(request_error(index, "invalid_operation"))
            continue
        reference, pin, name = operation[:3]
        if not is_safe_input_text(reference) or not is_safe_input_text(pin):
            errors.append(request_error(index, "invalid_operation"))
            continue
        if not reference or not pin:
            errors.append(request_error(index, "invalid_operation", reference or None, pin or None))
            continue
        label_type = "local"
        unit: int | None = None
        if len(operation) == 4:
            fourth = operation[3]
            if fourth == "g":
                label_type = "global"
            elif isinstance(fourth, int) and not isinstance(fourth, bool) and fourth > 0:
                unit = fourth
            else:
                errors.append(request_error(index, "invalid_operation", reference, pin))
                continue
        if len(operation) == 5:
            marker, candidate_unit = operation[3:]
            if marker != "g" or not isinstance(candidate_unit, int) or isinstance(candidate_unit, bool) or candidate_unit <= 0:
                errors.append(request_error(index, "invalid_operation", reference, pin))
                continue
            label_type = "global"
            unit = candidate_unit
        if not is_safe_input_text(name):
            errors.append(request_error(index, "invalid_name", reference, pin))
            continue
        if name.startswith("/"):
            if "/" in name[1:]:
                errors.append(request_error(index, "hierarchical_net_name_unsupported", reference, pin))
                continue
            name = name[1:]
        if not name:
            errors.append(request_error(index, "invalid_name", reference, pin))
            continue
        requests.append(Request(index, reference, pin, name, label_type, unit))
    return requests, errors


def load_batch(source: str) -> tuple[list[Request], list[dict[str, object]]]:
    try:
        if source.startswith("["):
            data = json.loads(source)
        elif source.startswith("@") and len(source) > 1:
            with open(source[1:], "rb") as file:
                data = json.loads(file.read().decode("utf-8"))
        else:
            return [], [{"code": "invalid_batch_source"}]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return [], [{"code": "invalid_batch_json"}]
    return normalize_batch(data)


def root_version(root: Node) -> str:
    version = root.child("version")
    if version is None:
        raise ToolError("missing_format_version")
    return node_value(version, 1, "missing_format_version")


@dataclass(frozen=True)
class Endpoint:
    x: int
    y: int
    direction: str


@dataclass
class Component:
    node: Node
    reference: str
    unit: int
    body_style: int
    lib_id: str
    x: int
    y: int
    rotation: int
    mirror: str | None


def property_value(symbol: Node, name: str) -> str | None:
    for property_node in symbol.children("property"):
        if node_value(property_node, 1) == name:
            return node_value(property_node, 2)
    return None


def find_components(root: Node) -> list[Component]:
    components: list[Component] = []
    root_uuid = root.child("uuid")
    root_path = f"/{node_value(root_uuid, 1)}" if root_uuid is not None else "/"
    for symbol in root.children("symbol"):
        lib_id_node = symbol.child("lib_id")
        if lib_id_node is None:
            continue
        reference = property_value(symbol, "Reference")
        if not reference:
            raise ToolError("ambiguous_component")
        at = symbol.child("at")
        unit_node = symbol.child("unit")
        if at is None or unit_node is None:
            raise ToolError("unsupported_symbol_geometry")
        x, y, rotation = parse_at(at, geometry=True)
        try:
            unit = int(node_value(unit_node, 1))
            body_node = symbol.child("body_style")
            body_style = int(node_value(body_node, 1)) if body_node else 1
        except ValueError as error:
            raise ToolError("unsupported_symbol_geometry") from error
        mirror_node = symbol.child("mirror")
        mirror: str | None = None
        if mirror_node is not None:
            mirror = node_value(mirror_node, 1)
            if mirror not in {"x", "y"} or len(mirror_node.scalar_values()) != 2:
                raise ToolError("unsupported_symbol_geometry")
        instances = symbol.child("instances")
        if instances is not None:
            for path in instances.children("project"):
                for instance_path in path.children("path"):
                    reference_node = instance_path.child("reference")
                    instance_reference = node_value(reference_node, 1) if reference_node is not None else None
                    if instance_reference is not None and instance_reference != reference:
                        raise ToolError("ambiguous_component")
                    if node_value(instance_path, 1) not in {"/", root_path}:
                        raise ToolError("hierarchical_instance_unsupported")
        components.append(
            Component(symbol, reference, unit, body_style, node_value(lib_id_node, 1), x, y, rotation, mirror)
        )
    return components


def lib_definitions(root: Node) -> dict[str, Node]:
    section = root.child("lib_symbols")
    if section is None:
        raise ToolError("missing_lib_symbols")
    definitions: dict[str, Node] = {}
    for node in section.children("symbol"):
        name = node_token(node, 1)
        if name is None:
            continue
        if name.value in definitions:
            raise ToolError("ambiguous_symbol_definition")
        definitions[name.value] = node
    return definitions


def definition_chain(definitions: dict[str, Node], lib_id: str) -> list[Node]:
    chain: list[Node] = []
    seen: set[str] = set()
    current = lib_id
    while current:
        if current in seen:
            raise ToolError("symbol_inheritance_cycle")
        seen.add(current)
        node = definitions.get(current)
        if node is None:
            raise ToolError("missing_symbol_definition")
        chain.append(node)
        extends = node.child("extends")
        parent = node_value(extends, 1) if extends is not None else ""
        if parent and ":" not in parent and ":" in current:
            parent = f"{current.split(':', 1)[0]}:{parent}"
        current = parent
    chain.reverse()
    return chain


def local_pin_nodes(definition: Node, unit: int, body_style: int) -> Iterable[Node]:
    for child in definition.children("symbol"):
        name_token = node_token(child, 1)
        if name_token is None:
            continue
        match = re.search(r"_(\d+)_(\d+)$", name_token.value)
        if match is None:
            continue
        child_unit, child_body = (int(match.group(1)), int(match.group(2)))
        if child_unit not in (0, unit) or child_body not in (0, body_style):
            continue
        yield from child.children("pin")


def transform(component: Component, local_x: int, local_y: int, vector: tuple[int, int]) -> tuple[int, int, tuple[int, int]]:
    # Symbol-library coordinates have +Y up; schematic coordinates have +Y down.
    x, y = local_x, -local_y
    vector_x, vector_y = vector[0], -vector[1]
    if component.rotation == 0:
        rotated_x, rotated_y = x, y
        direction_x, direction_y = vector_x, vector_y
    elif component.rotation == 90:
        rotated_x, rotated_y = y, -x
        direction_x, direction_y = vector_y, -vector_x
    elif component.rotation == 180:
        rotated_x, rotated_y = -x, -y
        direction_x, direction_y = -vector_x, -vector_y
    elif component.rotation == 270:
        rotated_x, rotated_y = -y, x
        direction_x, direction_y = -vector_y, vector_x
    else:  # guarded by parse_at
        raise ToolError("unsupported_symbol_geometry")
    # KiCad serializes the mirror axis in sheet orientation: rotate first, then
    # reflect over that sheet axis. This order is characterized by the saved
    # KiCad 10 fixture for both mirror variants.
    if component.mirror == "x":
        rotated_y = -rotated_y
        direction_y = -direction_y
    elif component.mirror == "y":
        rotated_x = -rotated_x
        direction_x = -direction_x
    return component.x + rotated_x, component.y + rotated_y, (direction_x, direction_y)


def direction_name(vector: tuple[int, int]) -> str:
    lookup = {(1, 0): "E", (0, -1): "N", (-1, 0): "W", (0, 1): "S"}
    if vector not in lookup:
        raise ToolError("unsupported_symbol_geometry")
    return lookup[vector]


def component_pins(component: Component, definitions: dict[str, Node]) -> list[tuple[str, Endpoint]]:
    pins: list[tuple[str, Endpoint]] = []
    for definition in definition_chain(definitions, component.lib_id):
        for pin in local_pin_nodes(definition, component.unit, component.body_style):
            number = pin.child("number")
            at = pin.child("at")
            if number is None or at is None:
                raise ToolError("unsupported_symbol_geometry")
            number_value = node_value(number, 1)
            local_x, local_y, pin_angle = parse_at(at, geometry=True)
            # Pin angle points from the electrical endpoint towards the symbol.
            inward = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[pin_angle]
            endpoint_x, endpoint_y, outward = transform(component, local_x, local_y, (-inward[0], -inward[1]))
            pins.append((number_value, Endpoint(endpoint_x, endpoint_y, direction_name(outward))))
    return pins


def resolve_endpoint(request: Request, components: list[Component], definitions: dict[str, Node]) -> Endpoint:
    candidates = [component for component in components if component.reference == request.reference]
    if not candidates:
        raise ToolError("component_not_found")
    if request.unit is not None:
        candidates = [component for component in candidates if component.unit == request.unit]
        if not candidates:
            raise ToolError("pin_not_found_in_unit")
    units: dict[int, int] = {}
    for component in candidates:
        units[component.unit] = units.get(component.unit, 0) + 1
    if any(count > 1 for count in units.values()):
        raise ToolError("ambiguous_component")
    matched: list[Endpoint] = []
    for component in candidates:
        matched.extend(endpoint for number, endpoint in component_pins(component, definitions) if number == request.pin)
    if not matched:
        raise ToolError("pin_not_found_in_unit" if request.unit is not None else "pin_not_found")
    endpoints = {(endpoint.x, endpoint.y, endpoint.direction) for endpoint in matched}
    physical_locations = {(endpoint.x, endpoint.y) for endpoint in matched}
    if len(physical_locations) != 1 or len(endpoints) != 1:
        raise ToolError("ambiguous_pin")
    x, y, direction = next(iter(endpoints))
    return Endpoint(x, y, direction)


def label_orientation(label_type: str, direction: str) -> tuple[int, tuple[str, ...]]:
    mapping = {
        "E": (0, ("left",)),
        "N": (90, ("left",)),
        "W": (180, ("right",)),
        "S": (270, ("right",)),
    }
    angle, horizontal = mapping[direction]
    return angle, horizontal if label_type == "global" else horizontal + ("bottom",)


def indexed_nodes(root: Node, head: str) -> dict[tuple[int, int], list[Node]]:
    result: dict[tuple[int, int], list[Node]] = {}
    for node in root.children(head):
        at = node.child("at")
        if at is None:
            continue
        x, y, _ = parse_at(at)
        result.setdefault((x, y), []).append(node)
    return result


def label_name(node: Node) -> str:
    return node_value(node, 1, "unsupported_label_at_pin")


def label_justify(node: Node) -> tuple[str, ...]:
    effects = node.child("effects")
    if effects is None:
        return ()
    justify = effects.child("justify")
    return tuple(justify.scalar_values()[1:]) if justify is not None else ()


def removable_span(text: str, node: Node) -> tuple[int, int]:
    """Remove a whole line only when the node is its sole meaningful content."""

    start = text.rfind("\n", 0, node.start) + 1
    newline = text.find("\n", node.end)
    end = len(text) if newline < 0 else newline + 1
    if text[start:node.start].strip() or text[node.end:end].strip():
        return node.start, node.end
    return start, end


def line_indent(text: str, offset: int) -> str:
    start = text.rfind("\n", 0, offset) + 1
    return text[start:offset]


def document_newline(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


@dataclass(frozen=True)
class Patch:
    start: int
    end: int
    replacement: str


@dataclass(frozen=True)
class SourceSnapshot:
    identity: tuple[int, ...]
    digest: str
    data: bytes
    mode: int
    uid: int
    gid: int
    flags: int | None
    xattrs: tuple[tuple[str, bytes], ...]


@dataclass(frozen=True)
class SourceLocation:
    path: Path
    directory_fd: int
    filename: str
    parent_identity: tuple[int, int]

    def descriptor_path(self, name: str | None = None) -> str:
        return f"/dev/fd/{self.directory_fd}/{self.filename if name is None else name}"


@dataclass(frozen=True)
class PreparedReplacement:
    name: str
    identity: tuple[int, ...]
    digest: str


def apply_patches(text: str, patches: Sequence[Patch]) -> str:
    ordered = sorted(patches, key=lambda patch: (patch.start, patch.end))
    last_end = -1
    for patch in ordered:
        if patch.start < last_end or patch.start > patch.end:
            raise ToolError("overlapping_patches")
        last_end = patch.end
    result = text
    for patch in reversed(ordered):
        result = result[:patch.start] + patch.replacement + result[patch.end:]
    return result


def render_global_property(x: int, y: int, indent: str, newline: str = "\n") -> str:
    nested = indent + "\t"
    deeper = nested + "\t"
    return newline.join(
        [
            f'{indent}(property "Intersheetrefs" "${{INTERSHEET_REFS}}"',
            f"{nested}(at {format_coordinate(x)} {format_coordinate(y)} 0)",
            f"{nested}(hide yes)",
            f"{nested}(show_name no)",
            f"{nested}(do_not_autoplace no)",
            f"{nested}(effects",
            f"{deeper}(font",
            f"{deeper}\t(size 1.27 1.27)",
            f"{deeper})",
            f"{nested})",
            f"{indent})",
            "",
        ]
    )


def render_new_label(
    request: Request,
    endpoint: Endpoint,
    base_indent: str,
    newline: str,
    object_uuid: str | None = None,
) -> str:
    angle, justify = label_orientation(request.label_type, endpoint.direction)
    x = format_coordinate(endpoint.x)
    y = format_coordinate(endpoint.y)
    indent = base_indent
    nested = indent + "\t"
    deeper = nested + "\t"
    lines = [f'{indent}({"global_label" if request.label_type == "global" else "label"} {quoted(request.name)}']
    if request.label_type == "global":
        lines.append(f"{nested}(shape passive)")
    lines.extend(
        [
            f"{nested}(at {x} {y} {angle})",
            f"{nested}(effects",
            f"{deeper}(font",
            f"{deeper}\t(size 1.27 1.27)",
            f"{deeper})",
            f"{deeper}(justify {' '.join(justify)})",
            f"{nested})",
            f'{nested}(uuid {quoted(object_uuid or str(uuid.uuid4()))})',
        ]
    )
    if request.label_type == "global":
        lines.extend(render_global_property(endpoint.x, endpoint.y, nested, newline).splitlines())
    lines.append(f"{indent})")
    return newline.join(lines) + newline


def is_default_intersheet_property(node: Node, endpoint: Endpoint) -> bool:
    """Return true only for the exact disposable KiCad default property."""

    if node.scalar_values() != ["property", "Intersheetrefs", "${INTERSHEET_REFS}"]:
        return False
    children = node.children()
    expected_heads = {"at", "hide", "show_name", "do_not_autoplace", "effects"}
    if {child.head for child in children} != expected_heads or len(children) != len(expected_heads):
        return False
    at = node.child("at")
    effects = node.child("effects")
    hide = node.child("hide")
    show_name = node.child("show_name")
    do_not_autoplace = node.child("do_not_autoplace")
    if (
        at is None
        or effects is None
        or hide is None
        or show_name is None
        or do_not_autoplace is None
        or parse_at(at) != (endpoint.x, endpoint.y, 0)
    ):
        return False
    if hide.scalar_values() != ["hide", "yes"]:
        return False
    if show_name.scalar_values() != ["show_name", "no"]:
        return False
    if do_not_autoplace.scalar_values() != ["do_not_autoplace", "no"]:
        return False
    font = effects.child("font")
    return (
        len(effects.children()) == 1
        and font is not None
        and len(font.children()) == 1
        and font.child("size") is not None
        and font.child("size").scalar_values() == ["size", "1.27", "1.27"]
    )


def global_label_can_convert_to_local(node: Node, endpoint: Endpoint) -> bool:
    allowed = {"shape", "at", "effects", "uuid", "property"}
    if any(child.head not in allowed for child in node.children()):
        return False
    if any(len(node.children(head)) != 1 for head in allowed):
        return False
    return is_default_intersheet_property(node.children("property")[0], endpoint)


def edit_existing_label(text: str, node: Node, request: Request, endpoint: Endpoint) -> Patch:
    """Return one source-preserving replacement for a modified existing label."""

    target_type = "global_label" if request.label_type == "global" else "label"
    current_type = node.head
    newline = document_newline(text)
    if current_type not in {"label", "global_label"}:
        raise ToolError("unsupported_label_at_pin")
    if current_type == "global_label" and target_type == "label":
        if not global_label_can_convert_to_local(node, endpoint):
            raise ToolError("unsupported_label_features")
    name_token = node_token(node, 1)
    at = node.child("at")
    if name_token is None or at is None:
        raise ToolError("unsupported_label_at_pin")
    angle, desired_justify = label_orientation(request.label_type, endpoint.direction)
    modifications: list[Patch] = []
    head_token = node_token(node, 0)
    if head_token is None:
        raise ToolError("unsupported_label_at_pin")
    if current_type != target_type:
        modifications.append(Patch(head_token.start, head_token.end, target_type))
    if name_token.value != request.name:
        modifications.append(Patch(name_token.start, name_token.end, quoted(request.name)))
    current_x, current_y, current_angle = parse_at(at)
    if (current_x, current_y, current_angle) != (endpoint.x, endpoint.y, angle):
        modifications.append(
            Patch(
                at.start,
                at.end,
                f"(at {format_coordinate(endpoint.x)} {format_coordinate(endpoint.y)} {angle})",
            )
        )
    effects = node.child("effects")
    if effects is None:
        at_line_end = text.find("\n", at.end, node.end)
        if at_line_end < 0:
            modifications.append(
                Patch(
                    at.end,
                    at.end,
                    f" (effects (font (size 1.27 1.27)) (justify {' '.join(desired_justify)}))",
                )
            )
        else:
            insertion = at_line_end + 1
            indent = line_indent(text, at.start)
            modifications.append(
                Patch(
                    insertion,
                    insertion,
                    f"{indent}(effects{newline}{indent}\t(font{newline}{indent}\t\t(size 1.27 1.27){newline}{indent}\t){newline}{indent}\t(justify {' '.join(desired_justify)}){newline}{indent}){newline}",
                )
            )
    else:
        justify = effects.child("justify")
        if label_justify(node) != desired_justify:
            rendered = f"(justify {' '.join(desired_justify)})"
            if justify is not None:
                modifications.append(Patch(justify.start, justify.end, rendered))
            else:
                closing_newline = text.rfind("\n", effects.start, effects.end - 1)
                if closing_newline < 0:
                    modifications.append(Patch(effects.end - 1, effects.end - 1, f" {rendered}"))
                else:
                    closing_line = closing_newline + 1
                    child = effects.child("font")
                    indent = line_indent(text, child.start) if child is not None else line_indent(text, effects.start) + "\t"
                    modifications.append(Patch(closing_line, closing_line, f"{indent}{rendered}{newline}"))
    if current_type == "label" and target_type == "global_label":
        at_line = text.rfind("\n", 0, at.start) + 1
        prefix = text[at_line:at.start]
        if prefix.strip():
            modifications.append(Patch(at.start, at.start, f"(shape passive) "))
        else:
            modifications.append(Patch(at_line, at_line, f"{prefix}(shape passive){newline}"))
        uuid_node = node.child("uuid")
        if uuid_node is None:
            raise ToolError("unsupported_label_features")
        insert_at = text.find("\n", uuid_node.end)
        if insert_at < 0:
            modifications.append(
                Patch(
                    uuid_node.end,
                    uuid_node.end,
                    f" {render_global_property(endpoint.x, endpoint.y, '', newline).rstrip()}",
                )
            )
        else:
            insert_at += 1
            indent = line_indent(text, uuid_node.start)
            modifications.append(Patch(insert_at, insert_at, render_global_property(endpoint.x, endpoint.y, indent, newline)))
    if current_type == "global_label" and target_type == "label":
        shape = node.child("shape")
        if shape is not None:
            start, end = removable_span(text, shape)
            modifications.append(Patch(start, end, ""))
        for property_node in node.children("property"):
            start, end = removable_span(text, property_node)
            modifications.append(Patch(start, end, ""))
    original = text[node.start:node.end]
    local = [Patch(patch.start - node.start, patch.end - node.start, patch.replacement) for patch in modifications]
    return Patch(node.start, node.end, apply_patches(original, local))


@dataclass
class Action:
    request: Request
    endpoint: Endpoint
    label: Node | None
    no_connect: Node | None
    changed: bool


def plan(root: Node, text: str, requests: list[Request]) -> tuple[list[Action], list[dict[str, object]]]:
    components = find_components(root)
    definitions = lib_definitions(root)
    resolved: list[tuple[Request, Endpoint]] = []
    errors: list[dict[str, object]] = []
    for request in requests:
        try:
            resolved.append((request, resolve_endpoint(request, components, definitions)))
        except ToolError as error:
            errors.append(request_error(request.index, error.code, request.reference, request.pin))
    target_groups: dict[tuple[int, int], list[Request]] = {}
    for request, endpoint in resolved:
        target_groups.setdefault((endpoint.x, endpoint.y), []).append(request)
    duplicate_indexes = {
        request.index
        for grouped in target_groups.values()
        if len(grouped) > 1
        for request in grouped
    }
    for request, _ in resolved:
        if request.index in duplicate_indexes:
            errors.append(request_error(request.index, "duplicate_target", request.reference, request.pin))
    local = indexed_nodes(root, "label")
    global_ = indexed_nodes(root, "global_label")
    no_connects = indexed_nodes(root, "no_connect")
    unsupported: dict[tuple[int, int], list[Node]] = {}
    for head in ("hierarchical_label", "netclass_flag", "directive_label"):
        for key, nodes in indexed_nodes(root, head).items():
            unsupported.setdefault(key, []).extend(nodes)
    actions: list[Action] = []
    for request, endpoint in resolved:
        key = (endpoint.x, endpoint.y)
        labels = local.get(key, []) + global_.get(key, [])
        if len(labels) > 1:
            errors.append(request_error(request.index, "multiple_labels_at_pin", request.reference, request.pin))
            continue
        if unsupported.get(key):
            errors.append(request_error(request.index, "unsupported_label_at_pin", request.reference, request.pin))
            continue
        ncs = no_connects.get(key, [])
        if len(ncs) > 1:
            errors.append(request_error(request.index, "multiple_no_connects_at_pin", request.reference, request.pin))
            continue
        label = labels[0] if labels else None
        expected_angle, expected_justify = label_orientation(request.label_type, endpoint.direction)
        unchanged = False
        if label is not None:
            try:
                label_at = label.child("at")
                if label_at is None:
                    raise ToolError("unsupported_label_at_pin")
                label_x, label_y, label_angle = parse_at(label_at)
                unchanged = (
                    label.head == ("global_label" if request.label_type == "global" else "label")
                    and label_name(label) == request.name
                    and (label_x, label_y, label_angle) == (endpoint.x, endpoint.y, expected_angle)
                    and label_justify(label) == expected_justify
                    and not ncs
                )
                if label.head == "global_label" and request.label_type == "local":
                    if not global_label_can_convert_to_local(label, endpoint):
                        raise ToolError("unsupported_label_features")
            except ToolError as error:
                errors.append(request_error(request.index, error.code, request.reference, request.pin))
                continue
        actions.append(Action(request, endpoint, label, ncs[0] if ncs else None, not unchanged))
    return actions, sorted(errors, key=lambda error: int(error.get("i", -1)))


def block_with_indent(block: str, source_indent: str, target_indent: str, newline: str) -> str:
    """Move one root child while retaining its relative indentation."""

    lines = block.splitlines()
    rendered: list[str] = []
    for index, line in enumerate(lines):
        if index and source_indent and line.startswith(source_indent):
            line = line[len(source_indent):]
        rendered.append(target_indent + line)
    return newline.join(rendered) + newline


def build_patches(root: Node, text: str, actions: Sequence[Action]) -> list[Patch]:
    patches: list[Patch] = []
    newline = document_newline(text)
    moved_starts: set[int] = set()
    insertions: dict[str, list[tuple[str, Callable[[str], str]]]] = {"label": [], "global_label": []}
    for action in actions:
        if not action.changed:
            continue
        if action.label is not None:
            edited = edit_existing_label(text, action.label, action.request, action.endpoint)
            target_head = "global_label" if action.request.label_type == "global" else "label"
            if action.label.head == target_head:
                patches.append(edited)
            else:
                uuid_node = action.label.child("uuid")
                if uuid_node is None:
                    raise ToolError("unsupported_label_features")
                object_uuid = node_value(uuid_node, 1, "unsupported_label_features")
                source_indent = line_indent(text, action.label.start)
                if source_indent.strip():
                    source_indent = ""
                block = edited.replacement
                insertions[target_head].append(
                    (
                        object_uuid,
                        lambda indent, block=block, source_indent=source_indent: block_with_indent(
                            block, source_indent, indent, newline
                        ),
                    )
                )
                moved_starts.add(action.label.start)
                start, end = removable_span(text, action.label)
                patches.append(Patch(start, end, ""))
        else:
            target_head = "global_label" if action.request.label_type == "global" else "label"
            object_uuid = str(uuid.uuid4())
            insertions[target_head].append(
                (
                    object_uuid,
                    lambda indent, action=action, object_uuid=object_uuid: render_new_label(
                        action.request, action.endpoint, indent, newline, object_uuid
                    ),
                )
            )
        if action.no_connect is not None:
            start, end = removable_span(text, action.no_connect)
            patches.append(Patch(start, end, ""))

    root_children = root.children()
    root_indent = "\t"
    for child in root_children:
        candidate = line_indent(text, child.start)
        if candidate and not candidate.strip():
            root_indent = candidate
            break

    def insertion_patch(anchor_offset: int, selected: Sequence[Callable[[str], str]]) -> Patch:
        line_start = text.rfind("\n", 0, anchor_offset) + 1
        prefix = text[line_start:anchor_offset]
        if prefix.strip():
            insert_at = anchor_offset
            indent = root_indent
        else:
            insert_at = line_start
            indent = prefix or root_indent
        return Patch(insert_at, insert_at, "".join(render(indent) for render in selected))

    def next_surviving_child(node: Node) -> Node | None:
        seen = False
        for child in root_children:
            if child is node:
                seen = True
                continue
            if seen and child.start not in moved_starts:
                return child
        return None

    later_heads = {
        "label": {"hierarchical_label", "global_label", "netclass_flag", "directive_label", "symbol", "sheet_instances"},
        "global_label": {"hierarchical_label", "netclass_flag", "directive_label", "symbol", "sheet_instances"},
    }
    for head, pending in insertions.items():
        if not pending:
            continue
        stable = [node for node in root.children(head) if node.start not in moved_starts]
        stable_keys = []
        for node in stable:
            uuid_node = node.child("uuid")
            if uuid_node is None:
                raise ToolError("unsupported_label_features")
            stable_keys.append((node_value(uuid_node, 1, "unsupported_label_features"), node))
        grouped: dict[int, list[Callable[[str], str]]] = {}
        for object_uuid, render in sorted(pending, key=lambda item: item[0]):
            following = next((node for key, node in stable_keys if key > object_uuid), None)
            if following is not None:
                anchor = following
            elif stable:
                anchor = next_surviving_child(stable[-1])
            else:
                anchor = next(
                    (
                        node
                        for node in root_children
                        if node.start not in moved_starts and node.head in later_heads[head]
                    ),
                    None,
                )
            offset = anchor.start if anchor is not None else root.end - 1
            grouped.setdefault(offset, []).append(render)
        for offset, selected in grouped.items():
            patches.append(insertion_patch(offset, selected))
    return patches


def verify_result(text: str, requests: Sequence[Request]) -> None:
    root = parse(text)
    version = root_version(root)
    if version not in SUPPORTED_FORMAT_VERSIONS:
        raise ToolError("unsupported_format_version")
    components = find_components(root)
    definitions = lib_definitions(root)
    local = indexed_nodes(root, "label")
    global_ = indexed_nodes(root, "global_label")
    ncs = indexed_nodes(root, "no_connect")
    for request in requests:
        endpoint = resolve_endpoint(request, components, definitions)
        key = (endpoint.x, endpoint.y)
        labels = local.get(key, []) + global_.get(key, [])
        angle, justification = label_orientation(request.label_type, endpoint.direction)
        if len(labels) != 1 or key in ncs:
            raise ToolError("post_patch_verification_failed")
        label = labels[0]
        at = label.child("at")
        if at is None or label.head != ("global_label" if request.label_type == "global" else "label"):
            raise ToolError("post_patch_verification_failed")
        if label_name(label) != request.name or parse_at(at) != (endpoint.x, endpoint.y, angle) or label_justify(label) != justification:
            raise ToolError("post_patch_verification_failed")


def source_xattrs(path: Path) -> tuple[tuple[str, bytes], ...]:
    """Read extended attributes so replacement does not silently lose them."""

    if not hasattr(os, "listxattr") or not hasattr(os, "getxattr"):
        return ()
    source_name = os.fspath(path)
    try:
        names = os.listxattr(source_name, follow_symlinks=False)
        return tuple(sorted((name, os.getxattr(source_name, name, follow_symlinks=False)) for name in names))
    except (TypeError, NotImplementedError):
        # These APIs exist but do not expose no-follow support on a few older
        # Python/platform combinations. The source itself is still protected
        # by the lstat/open checks in snapshot().
        try:
            names = os.listxattr(source_name)
            return tuple(sorted((name, os.getxattr(source_name, name)) for name in names))
        except OSError as error:
            raise ToolError("source_read_failed", str(error)) from error
    except OSError as error:
        raise ToolError("source_read_failed", str(error)) from error


def source_identity(info: os.stat_result, xattrs: tuple[tuple[str, bytes], ...]) -> tuple[int, ...]:
    attribute_digest = hashlib.sha256()
    for name, value in xattrs:
        attribute_digest.update(name.encode("utf-8"))
        attribute_digest.update(b"\0")
        attribute_digest.update(value)
        attribute_digest.update(b"\0")
    return (
        info.st_dev,
        info.st_ino,
        info.st_mtime_ns,
        info.st_ctime_ns,
        info.st_size,
        stat.S_IMODE(info.st_mode),
        info.st_uid,
        info.st_gid,
    ) + (int(attribute_digest.hexdigest()[:16], 16),)


def open_source_location(path: Path) -> SourceLocation:
    """Keep the parent directory stable for the full transaction."""

    open_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    directory_fd: int | None = None
    try:
        directory_fd = os.open(path.parent, open_flags)
        parent = os.fstat(directory_fd)
    except OSError as error:
        if directory_fd is not None:
            os.close(directory_fd)
        raise ToolError("source_read_failed", str(error)) from error
    return SourceLocation(path, directory_fd, path.name, (parent.st_dev, parent.st_ino))


def location_is_current(location: SourceLocation) -> bool:
    try:
        current_parent = location.path.parent.stat()
    except OSError:
        return False
    return (current_parent.st_dev, current_parent.st_ino) == location.parent_identity


def snapshot_named(
    location: SourceLocation,
    filename: str,
    *,
    missing_code: str,
    failure_code: str,
) -> SourceSnapshot:
    """Read one regular, non-symlink file relative to the held directory."""

    try:
        link_info = os.stat(filename, dir_fd=location.directory_fd, follow_symlinks=False)
    except FileNotFoundError as error:
        raise ToolError(missing_code) from error
    except OSError as error:
        raise ToolError(failure_code, str(error)) from error
    if stat.S_ISLNK(link_info.st_mode):
        raise ToolError("symlink_unsupported" if filename == location.filename else failure_code)
    if not stat.S_ISREG(link_info.st_mode):
        raise ToolError("unsupported_source_type" if filename == location.filename else failure_code)
    open_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(filename, open_flags, dir_fd=location.directory_fd)
    except OSError as error:
        if error.errno == errno.ELOOP and filename == location.filename:
            raise ToolError("symlink_unsupported") from error
        raise ToolError(failure_code, str(error)) from error
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise ToolError("unsupported_source_type" if filename == location.filename else failure_code)
        chunks: list[bytes] = []
        while True:
            chunk = os.read(descriptor, 1024 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
    except OSError as error:
        raise ToolError(failure_code, str(error)) from error
    finally:
        os.close(descriptor)
    try:
        current_link_info = os.stat(filename, dir_fd=location.directory_fd, follow_symlinks=False)
    except OSError as error:
        raise ToolError(failure_code, str(error)) from error
    if (
        stat.S_ISLNK(current_link_info.st_mode)
        or not stat.S_ISREG(current_link_info.st_mode)
        or (current_link_info.st_dev, current_link_info.st_ino) != (info.st_dev, info.st_ino)
    ):
        raise ToolError(failure_code)
    path = location.path if filename == location.filename else location.path.parent / filename
    xattrs = source_xattrs(path)
    try:
        final_link_info = os.stat(filename, dir_fd=location.directory_fd, follow_symlinks=False)
    except OSError as error:
        raise ToolError(failure_code, str(error)) from error
    if (final_link_info.st_dev, final_link_info.st_ino) != (info.st_dev, info.st_ino):
        raise ToolError(failure_code)
    flags = getattr(info, "st_flags", None)
    if flags not in (None, 0):
        raise ToolError("metadata_preservation_failed", "file flags are unsupported")
    return SourceSnapshot(
        source_identity(info, xattrs),
        hashlib.sha256(b"".join(chunks)).hexdigest(),
        b"".join(chunks),
        stat.S_IMODE(info.st_mode),
        info.st_uid,
        info.st_gid,
        flags,
        xattrs,
    )


def snapshot(location: SourceLocation) -> SourceSnapshot:
    """Read one regular, non-symlink source and its replacement metadata."""

    return snapshot_named(
        location,
        location.filename,
        missing_code="schematic_not_found",
        failure_code="source_read_failed",
    )


def copy_darwin_extended_metadata(source_descriptor: int, temporary_descriptor: int) -> None:
    """Copy macOS xattrs and ACLs, absent from Python's macOS ``os`` API."""

    try:
        library = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        copyfile = library.fcopyfile
        copyfile.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32)
        copyfile.restype = ctypes.c_int
        # COPYFILE_XATTR | COPYFILE_ACL; deliberately excludes data and stat.
        if copyfile(source_descriptor, temporary_descriptor, None, 0x00000005) != 0:
            raise OSError(ctypes.get_errno(), "copyfile metadata failed")
    except OSError as error:
        raise ToolError("metadata_preservation_failed", str(error)) from error


def clear_darwin_acl(descriptor: int) -> None:
    """Remove inherited ACL entries before copying the source ACL exactly."""

    library = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    acl_init = library.acl_init
    acl_init.argtypes = (ctypes.c_int,)
    acl_init.restype = ctypes.c_void_p
    acl_set_fd = library.acl_set_fd_np
    acl_set_fd.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_int)
    acl_set_fd.restype = ctypes.c_int
    acl_free = library.acl_free
    acl_free.argtypes = (ctypes.c_void_p,)
    acl_free.restype = ctypes.c_int
    acl = acl_init(0)
    if not acl:
        raise ToolError("metadata_preservation_failed", "could not allocate an empty ACL")
    try:
        if acl_set_fd(descriptor, acl, 0x00000100) != 0:  # ACL_TYPE_EXTENDED
            raise ToolError("metadata_preservation_failed", os.strerror(ctypes.get_errno()))
    finally:
        acl_free(acl)


def copy_source_metadata(location: SourceLocation, temporary_name: str, source: SourceSnapshot) -> None:
    descriptor = os.open(temporary_name, os.O_RDONLY, dir_fd=location.directory_fd)
    source_descriptor: int | None = None
    try:
        if sys.platform == "darwin":
            clear_darwin_acl(descriptor)
            source_descriptor = os.open(
                location.filename,
                os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
                dir_fd=location.directory_fd,
            )
            copy_darwin_extended_metadata(source_descriptor, descriptor)
        if sys.platform != "darwin" and hasattr(os, "setxattr"):
            temporary_path = os.fspath(location.path.parent / temporary_name)
            for name, value in source.xattrs:
                os.setxattr(temporary_path, name, value)
        current = os.fstat(descriptor)
        if (current.st_uid, current.st_gid) != (source.uid, source.gid):
            os.fchown(descriptor, source.uid, source.gid)
        os.fchmod(descriptor, source.mode)
    finally:
        if source_descriptor is not None:
            os.close(source_descriptor)
        os.close(descriptor)


def prepare_atomic(location: SourceLocation, data: bytes, source: SourceSnapshot) -> PreparedReplacement:
    """Create and flush a same-directory replacement before the final check."""

    temporary_name: str | None = None
    try:
        for _ in range(100):
            candidate = f".{location.filename}.{uuid.uuid4().hex}"
            try:
                descriptor = os.open(
                    candidate,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                    0o600,
                    dir_fd=location.directory_fd,
                )
                temporary_name = candidate
                break
            except FileExistsError:
                continue
        else:
            raise ToolError("write_failed", "could not allocate a temporary filename")
        try:
            written = 0
            while written < len(data):
                written += os.write(descriptor, data[written:])
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        copy_source_metadata(location, temporary_name, source)
        descriptor = os.open(temporary_name, os.O_RDONLY, dir_fd=location.directory_fd)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        prepared = snapshot_named(
            location,
            temporary_name,
            missing_code="write_failed",
            failure_code="write_failed",
        )
        return PreparedReplacement(temporary_name, prepared.identity, prepared.digest)
    except (OSError, ToolError) as error:
        discard_prepared(location, temporary_name)
        if isinstance(error, ToolError):
            raise
        raise ToolError("write_failed", str(error)) from error


def discard_prepared(location: SourceLocation, temporary_name: str | None) -> bool:
    if temporary_name is not None:
        try:
            os.unlink(temporary_name, dir_fd=location.directory_fd)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            # Cleanup must never hide the transaction's stable error. Reduce
            # access to an undeletable residue and retry once in case the
            # original failure was transient or caused by its own ACL.
            try:
                descriptor = os.open(temporary_name, os.O_RDONLY, dir_fd=location.directory_fd)
                try:
                    if sys.platform == "darwin":
                        try:
                            clear_darwin_acl(descriptor)
                        except ToolError:
                            pass
                    os.fchmod(descriptor, 0)
                finally:
                    os.close(descriptor)
                os.unlink(temporary_name, dir_fd=location.directory_fd)
                return True
            except OSError:
                return False
            except ToolError:
                return False
    return True


def replace_prepared(location: SourceLocation, temporary_name: str) -> None:
    try:
        os.replace(
            temporary_name,
            location.filename,
            src_dir_fd=location.directory_fd,
            dst_dir_fd=location.directory_fd,
        )
        try:
            os.fsync(location.directory_fd)
        except OSError:
            # The replacement is already committed.  Reporting this as a
            # failed transaction would lie to callers; directory fsync is a
            # best-effort durability enhancement on platforms that support it.
            pass
    except OSError as error:
        raise ToolError("write_failed", str(error)) from error


def apply_to_path(
    path: Path,
    requests: list[Request],
    initial_errors: Sequence[dict[str, object]] = (),
    before_commit: Callable[[], None] | None = None,
) -> dict[str, object]:
    location = open_source_location(path)
    try:
        source = snapshot(location)
        try:
            text = source.data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ToolError("invalid_utf8") from error
        root = parse(text)
        version = root_version(root)
        if version not in SUPPORTED_FORMAT_VERSIONS:
            raise ToolError("unsupported_format_version")
        actions, errors = plan(root, text, requests)
        errors = [*initial_errors, *errors]
        if errors:
            return {"ok": False, "errors": sorted(errors, key=lambda error: int(error.get("i", -1)))}
        if not actions:
            return {"ok": True, "changed": 0, "unchanged": 0, "removed_nc": 0}
        patches = build_patches(root, text, actions)
        changed_actions = [action for action in actions if action.changed]
        if not changed_actions:
            return {"ok": True, "changed": 0, "unchanged": len(actions), "removed_nc": 0}
        result = apply_patches(text, patches)
        verify_result(result, requests)
        prepared: PreparedReplacement | None = None
        try:
            prepared = prepare_atomic(location, result.encode("utf-8"), source)
            if before_commit is not None:
                before_commit()
            try:
                current = snapshot(location)
            except ToolError as error:
                raise ToolError("source_changed") from error
            if not location_is_current(location) or current.identity != source.identity or current.digest != source.digest:
                raise ToolError("source_changed")
            current_prepared = snapshot_named(
                location,
                prepared.name,
                missing_code="write_failed",
                failure_code="write_failed",
            )
            if current_prepared.identity != prepared.identity or current_prepared.digest != prepared.digest:
                raise ToolError("write_failed")
            replace_prepared(location, prepared.name)
            prepared = None
        finally:
            discard_prepared(location, prepared.name if prepared is not None else None)
        return {
            "ok": True,
            "changed": len(changed_actions),
            "unchanged": len(actions) - len(changed_actions),
            "removed_nc": sum(1 for action in changed_actions if action.no_connect is not None),
        }
    finally:
        os.close(location.directory_fd)


def emit(value: dict[str, object]) -> None:
    print(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if len(arguments) != 2:
        emit({"ok": False, "errors": [{"code": "invalid_arguments"}]})
        return 1
    schematic, batch_source = Path(arguments[0]), arguments[1]
    requests, errors = load_batch(batch_source)
    if errors and not requests:
        emit({"ok": False, "errors": errors})
        return 1
    # A validated empty declarative batch is a guaranteed no-op and needs no
    # schema read, which keeps validation usable in isolation.
    if not requests:
        emit({"ok": True, "changed": 0, "unchanged": 0, "removed_nc": 0})
        return 0
    try:
        result = apply_to_path(schematic, requests, errors)
    except RecursionError:
        emit({"ok": False, "errors": [*errors, {"code": "invalid_s_expression"}]})
        return 1
    except ToolError as error:
        emit({"ok": False, "errors": [*errors, {"code": error.code}]})
        return 1
    emit(result)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
