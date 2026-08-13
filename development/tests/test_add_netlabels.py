#!/usr/bin/env python3
"""Unit and end-to-end tests for the standalone KiCad 10 net-label tool."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path


REPOSITORY = Path(__file__).resolve().parents[2]
SCRIPT = REPOSITORY / "skill/scripts/add_netlabels.py"
FIXTURE = REPOSITORY / "development/tests/fixtures/netlabels-kicad10/netlabels_kicad10.kicad_sch"
NEGATIVE_FIXTURE = REPOSITORY / "development/tests/fixtures/netlabels-kicad10-negative/netlabels_kicad10_negative.kicad_sch"
ORACLES = FIXTURE.with_name("oracles.json")
KICAD_CLI = Path(os.environ.get("KICAD_CLI", "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"))

specification = importlib.util.spec_from_file_location("add_netlabels", SCRIPT)
assert specification and specification.loader
netlabels = importlib.util.module_from_spec(specification)
sys.modules[specification.name] = netlabels
specification.loader.exec_module(netlabels)


def read_document(path: Path):
    return netlabels.parse(path.read_bytes().decode("utf-8"))


def label_at(root, endpoint):
    labels = netlabels.indexed_nodes(root, "label").get((endpoint.x, endpoint.y), [])
    labels += netlabels.indexed_nodes(root, "global_label").get((endpoint.x, endpoint.y), [])
    return labels


def net_membership(path: Path) -> dict[tuple[str, str], str]:
    root = ElementTree.parse(path).getroot()
    result: dict[tuple[str, str], str] = {}
    for net in root.findall("./nets/net"):
        name = net.get("name")
        assert name is not None
        for node in net.findall("node"):
            reference = node.get("ref")
            pin = node.get("pin")
            assert reference is not None and pin is not None
            result[(reference, pin)] = name
    return result


class NetLabelToolTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="netlabels-test-")
        self.work = Path(self.temporary.name)
        self.schematic = self.work / "fixture.kicad_sch"
        shutil.copyfile(FIXTURE, self.schematic)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_tool(self, batch: object | str, *, path: Path | None = None):
        source = batch if isinstance(batch, str) else json.dumps(batch, ensure_ascii=False)
        completed = subprocess.run(
            [sys.executable, str(SCRIPT), str(path or self.schematic), source],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertTrue(completed.stdout.endswith("\n"), completed)
        self.assertEqual(len(completed.stdout.splitlines()), 1, completed)
        return completed, json.loads(completed.stdout)

    def endpoint(self, operation: list[object]):
        requests, errors = netlabels.normalize_batch([operation])
        self.assertFalse(errors)
        root = read_document(self.schematic)
        first_component_offset = min(node.start for node in root.children("symbol") if node.child("lib_id") is not None)
        return netlabels.resolve_endpoint(requests[0], netlabels.find_components(root), netlabels.lib_definitions(root))

    def test_batch_validation_and_normalization(self) -> None:
        requests, errors = netlabels.normalize_batch(
            [["U1", "4", "GND"], ["U1", "7", "PWM_OUT", 2], ["J1", "1", "/VBUS", "g"], ["J1", "2", "UTF-8 Ω", "g", 2]]
        )
        self.assertFalse(errors)
        self.assertEqual([(item.label_type, item.unit, item.name) for item in requests], [("local", None, "GND"), ("local", 2, "PWM_OUT"), ("global", None, "VBUS"), ("global", 2, "UTF-8 Ω")])
        _, errors = netlabels.normalize_batch([["U1", "1", "/sheet/FOO"], ["U1", "1", "", 0], ["U1", 1, "X"], ["U1", "1", "X", "bad"]])
        self.assertEqual([error["code"] for error in errors], ["hierarchical_net_name_unsupported", "invalid_operation", "invalid_operation", "invalid_operation"])

    def test_kicad10_comment_and_string_lexing(self) -> None:
        root = netlabels.parse('(kicad_sch\n  # disabled: (label "NEVER_TOUCH")\n  (version 20260306)\n)')
        self.assertEqual(netlabels.root_version(root), "20260306")
        with self.assertRaisesRegex(netlabels.ToolError, "invalid_token"):
            netlabels.parse('(kicad_sch (version 20260306) # trailing\n)')
        with self.assertRaises(netlabels.ToolError):
            netlabels.parse('(kicad_sch\n  #| not a block comment\n  still not a comment\n  |#\n  (version 20260306)\n)')
        token = netlabels.lex('"A\\\\B\\\"C\\n\\t\\x41\\q"')[0]
        self.assertEqual(token.value, 'A\\B"C\n\tA\\q')
        self.assertEqual(netlabels.lex('"\\xC3\\xA9 \\303\\251"')[0].value, "é é")
        with self.assertRaisesRegex(netlabels.ToolError, "invalid_escape"):
            netlabels.lex('"invalid \\x80"')
        literal = 'quote " and slash \\x41 Ω'
        self.assertEqual(netlabels.lex(netlabels.quoted(literal))[0].value, literal)

    def test_coordinate_parser_canonicalizes_only_tiny_decimal_noise(self) -> None:
        accepted = {
            "528.3199999999999": 5_283_200,
            "337.82000000000005": 3_378_200,
            "+1.000000001": 10_000,
            "0.999999999": 10_000,
            "-1.000000001": -10_000,
            "-0.999999999": -10_000,
            "0.000000001": 0,
            "-0.000000001": 0,
            "1.2300": 12_300,
        }
        for value, expected in accepted.items():
            with self.subTest(value=value):
                self.assertEqual(netlabels.parse_coordinate(value), expected)

        for value in (
            "1.0000000011",
            "0.9999999989",
            "-1.0000000011",
            "1.00001",
            "1.00005",
            "1e0",
            "NaN",
            "Infinity",
            "١.٢٣٤٥",
            "１.２３４５",
            ".5",
            "1.",
            "",
        ):
            with self.subTest(value=value):
                with self.assertRaises(netlabels.ToolError) as error:
                    netlabels.parse_coordinate(value)
                self.assertEqual(error.exception.code, "unsupported_coordinate")

    def test_kicad_hex_and_octal_escapes_are_compared_by_decoded_value(self) -> None:
        source = self.schematic.read_text(encoding="utf-8")
        label = '''\t(label "A\\x65\\102"
\t\t(at 119.38 55.88 90)
\t\t(effects (font (size 1.27 1.27)) (justify left bottom))
\t\t(uuid "a1111111-1111-4111-8111-111111111111")
\t)
'''
        source = source.replace('\t(global_label "ORACLE_GLOBAL"', label + '\t(global_label "ORACLE_GLOBAL"', 1)
        self.schematic.write_text(source, encoding="utf-8", newline="")
        before = self.schematic.read_bytes()
        completed, result = self.run_tool([["R3", "1", "AeB"]])
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(result, {"ok": True, "changed": 0, "unchanged": 1, "removed_nc": 0})
        self.assertEqual(self.schematic.read_bytes(), before)
        netlist = self.work / "escaped.xml"
        self.run_kicad_cli(
            "sch", "export", "netlist", "--format", "kicadxml", "--output", netlist, self.schematic
        )
        self.assertEqual(net_membership(netlist)[("R3", "1")], "/AeB")

        literal = r"A\x65\102"
        completed, result = self.run_tool([["R3", "1", literal]])
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(result["changed"], 1)
        self.run_kicad_cli(
            "sch", "export", "netlist", "--format", "kicadxml", "--output", netlist, self.schematic
        )
        self.assertEqual(net_membership(netlist)[("R3", "1")], f"/{literal}")

    def test_control_and_surrogate_input_are_rejected_without_writing(self) -> None:
        before = self.schematic.read_bytes()
        for batch, code in [
            ('[["R3","1","BAD\\u0000"]]', "invalid_name"),
            ('[["R3","1","BAD\\u001f"]]', "invalid_name"),
            ('[["R3","1","BAD\\ud800"]]', "invalid_name"),
            ('[["R3\\ud800","1","BAD"]]', "invalid_operation"),
        ]:
            with self.subTest(batch=batch):
                completed, result = self.run_tool(batch)
                self.assertNotEqual(completed.returncode, 0)
                self.assertEqual(result["errors"][0]["code"], code)
                self.assertEqual(self.schematic.read_bytes(), before)
        completed, result = self.run_tool([["R3", "1", 'quote " and slash \\x41 Ω']])
        self.assertEqual(completed.returncode, 0)
        self.assertTrue(result["ok"])

    def test_json_decoder_recursion_returns_stable_json_without_traceback(self) -> None:
        original_loads = netlabels.json.loads
        stdout = io.StringIO()
        stderr = io.StringIO()

        def recursive_loads(_source: object):
            raise RecursionError

        netlabels.json.loads = recursive_loads
        try:
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                returncode = netlabels.main([str(self.schematic), "[]"])
        finally:
            netlabels.json.loads = original_loads
        self.assertEqual(returncode, 1)
        self.assertEqual(stdout.getvalue(), '{"ok":false,"errors":[{"code":"invalid_batch_json"}]}\n')
        self.assertEqual(stderr.getvalue(), "")

    def test_deep_schematic_nesting_returns_stable_json_without_traceback(self) -> None:
        depth = sys.getrecursionlimit() + 100
        source = "(kicad_sch (version 20260306) " + "(" * depth + "x" + ")" * depth + ")"
        self.schematic.write_text(source, encoding="utf-8", newline="")
        before = self.schematic.read_bytes()
        completed, result = self.run_tool([["R3", "1", "DEEP"]])
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(result, {"ok": False, "errors": [{"code": "invalid_s_expression"}]})
        self.assertNotIn("Traceback", completed.stderr)
        self.assertEqual(self.schematic.read_bytes(), before)

    def test_kicad10_fixture_matches_saved_orientation_oracles(self) -> None:
        oracle = json.loads(ORACLES.read_text(encoding="utf-8"))
        root = read_document(self.schematic)
        self.assertEqual(netlabels.root_version(root), oracle["format_version"])
        components = netlabels.find_components(root)
        definitions = netlabels.lib_definitions(root)
        for item in oracle["pin_orientation_oracles"]:
            requests, errors = netlabels.normalize_batch(
                [[item["reference"], item["pin"], item["label"], "g"]] if item["type"] == "global" else [[item["reference"], item["pin"], item["label"]]]
            )
            self.assertFalse(errors)
            endpoint = netlabels.resolve_endpoint(requests[0], components, definitions)
            self.assertEqual(endpoint.direction, item["direction"])
            label = label_at(root, endpoint)[0]
            self.assertEqual(label.head, "global_label" if item["type"] == "global" else "label")
            x, y, angle = netlabels.parse_at(label.child("at"))
            self.assertEqual([netlabels.format_coordinate(x), netlabels.format_coordinate(y), angle], [str(item["at"][0]), str(item["at"][1]), item["at"][2]])
            self.assertEqual(list(netlabels.label_justify(label)), item["justify"])

    def test_empty_batch_is_noop_without_schema_read(self) -> None:
        completed, result = self.run_tool([], path=self.work / "does-not-exist.kicad_sch")
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(result, {"ok": True, "changed": 0, "unchanged": 0, "removed_nc": 0})

    def test_inline_and_file_input_are_equivalent(self) -> None:
        batch = [["R3", "1", "INLINE"]]
        inline, inline_result = self.run_tool(batch)
        self.assertEqual(inline.returncode, 0)
        other = self.work / "other.kicad_sch"
        shutil.copyfile(FIXTURE, other)
        batch_file = self.work / "batch.json"
        batch_file.write_text(json.dumps(batch), encoding="utf-8")
        from_file, file_result = self.run_tool(f"@{batch_file}", path=other)
        self.assertEqual(from_file.returncode, 0)
        self.assertEqual(inline_result, file_result)
        endpoint = self.endpoint(batch[0])
        root = read_document(self.schematic)
        self.assertEqual(netlabels.label_name(label_at(root, endpoint)[0]), "INLINE")

    def test_all_cardinal_directions_global_and_local_creation(self) -> None:
        batch = [
            ["R3", "1", "NORTH"],
            ["U1", "1", "EAST"],
            ["J1", "5", "WEST", "g"],
            ["R2", "2", "SOUTH"],
            ["R4", "1", "NC_CLEARED"],
        ]
        completed, result = self.run_tool(batch)
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(result, {"ok": True, "changed": 5, "unchanged": 0, "removed_nc": 1})
        root = read_document(self.schematic)
        first_component_offset = min(node.start for node in root.children("symbol") if node.child("lib_id") is not None)
        expected = {
            "NORTH": (90, ("left", "bottom"), "label"),
            "EAST": (0, ("left", "bottom"), "label"),
            "WEST": (180, ("right",), "global_label"),
            "SOUTH": (270, ("right", "bottom"), "label"),
            "NC_CLEARED": (90, ("left", "bottom"), "label"),
        }
        for operation in batch:
            endpoint = self.endpoint(operation)
            labels = label_at(root, endpoint)
            self.assertEqual(len(labels), 1)
            label = labels[0]
            angle, justification, kind = expected[operation[2]]
            self.assertEqual(label.head, kind)
            self.assertEqual(netlabels.label_name(label), operation[2])
            self.assertEqual(netlabels.parse_at(label.child("at"))[2], angle)
            self.assertEqual(netlabels.label_justify(label), justification)
            self.assertLess(label.start, first_component_offset)
            if kind == "global_label":
                self.assertEqual(netlabels.node_value(label.child("shape"), 1), "passive")
                self.assertTrue(any(netlabels.is_default_intersheet_property(node, endpoint) for node in label.children("property")))
        self.assertFalse(netlabels.indexed_nodes(root, "no_connect").get((self.endpoint(batch[-1]).x, self.endpoint(batch[-1]).y)))

    def test_new_labels_preserve_root_local_then_global_order(self) -> None:
        completed, result = self.run_tool([["J1", "5", "NEW_GLOBAL", "g"], ["R3", "1", "NEW_LOCAL"]])
        self.assertEqual(completed.returncode, 0)
        self.assertTrue(result["ok"])
        root = read_document(self.schematic)
        heads = [node.head for node in root.children()]
        local_positions = [index for index, head in enumerate(heads) if head == "label"]
        global_positions = [index for index, head in enumerate(heads) if head == "global_label"]
        component_positions = [index for index, node in enumerate(root.children()) if node.head == "symbol" and node.child("lib_id") is not None]
        self.assertLess(max(local_positions), min(global_positions))
        self.assertLess(max(global_positions), min(component_positions))
        for head in ("label", "global_label"):
            uuids = [netlabels.node_value(node.child("uuid"), 1) for node in root.children(head)]
            self.assertEqual(uuids, sorted(uuids))

    def test_netclass_flag_at_pin_is_rejected_without_writing(self) -> None:
        source = self.schematic.read_text(encoding="utf-8")
        first_symbol = min(
            node.start for node in netlabels.parse(source).children("symbol") if node.child("lib_id") is not None
        )
        insert_at = source.rfind("\n", 0, first_symbol) + 1
        flag = '''\t(netclass_flag "FLAG_AT_R3_1"
\t\t(length 2.54)
\t\t(shape dot)
\t\t(at 119.38 55.88 0)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t\t(justify left)
\t\t)
\t\t(uuid "dddddddd-dddd-4ddd-8ddd-dddddddddddd")
\t)
'''
        self.schematic.write_text(source[:insert_at] + flag + source[insert_at:], encoding="utf-8", newline="")
        self.run_kicad_cli(
            "sch", "export", "netlist", "--format", "kicadxml", "--output", self.work / "flag.xml", self.schematic
        )
        before = self.schematic.read_bytes()
        digest = hashlib.sha256(before).hexdigest()
        completed, result = self.run_tool([["R3", "1", "MUST_NOT_BE_ADDED"]])
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(result["errors"][0]["code"], "unsupported_label_at_pin")
        self.assertEqual(self.schematic.read_bytes(), before)
        self.assertEqual(hashlib.sha256(self.schematic.read_bytes()).hexdigest(), digest)

    def test_new_global_precedes_hierarchical_and_netclass_flags_on_resave(self) -> None:
        source = self.schematic.read_text(encoding="utf-8")
        root = netlabels.parse(source)
        source = netlabels.apply_patches(
            source,
            [
                netlabels.Patch(*netlabels.removable_span(source, node), "")
                for node in root.children("global_label")
            ],
        )
        first_symbol = min(
            node.start for node in netlabels.parse(source).children("symbol") if node.child("lib_id") is not None
        )
        insert_at = source.rfind("\n", 0, first_symbol) + 1
        sentinels = '''\t(hierarchical_label "HIERARCHICAL_SENTINEL"
\t\t(shape input)
\t\t(at 25.4 25.4 0)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t\t(justify left)
\t\t)
\t\t(uuid "cccccccc-cccc-4ccc-8ccc-cccccccccccc")
\t)
\t(netclass_flag "NETCLASS_SENTINEL"
\t\t(length 2.54)
\t\t(shape dot)
\t\t(at 30.48 25.4 0)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t\t(justify left)
\t\t)
\t\t(uuid "dddddddd-dddd-4ddd-8ddd-dddddddddddd")
\t)
'''
        self.schematic.write_text(
            source[:insert_at] + sentinels + source[insert_at:], encoding="utf-8", newline=""
        )
        completed, result = self.run_tool([["R3", "1", "CANONICAL_GLOBAL", "g"]])
        self.assertEqual(completed.returncode, 0)
        self.assertTrue(result["ok"])
        root = read_document(self.schematic)
        ordered = [
            node.head
            for node in root.children()
            if node.head in {"label", "global_label", "hierarchical_label", "netclass_flag"}
        ]
        self.assertEqual(
            ordered,
            ["label"] * len(root.children("label"))
            + ["global_label", "hierarchical_label", "netclass_flag"],
        )
        resaved = self.work / "resaved.kicad_sch"
        shutil.copyfile(self.schematic, resaved)
        self.run_kicad_cli("sch", "upgrade", "--force", resaved)
        self.assertEqual(resaved.read_bytes(), self.schematic.read_bytes())

    def test_compact_root_insertion_stays_inside_the_document(self) -> None:
        self.schematic.write_text(" ".join(self.schematic.read_text(encoding="utf-8").splitlines()), encoding="utf-8", newline="")
        completed, result = self.run_tool([["R3", "1", "COMPACT_INSERT"]])
        self.assertEqual(completed.returncode, 0)
        self.assertTrue(result["ok"])
        root = read_document(self.schematic)
        endpoint = self.endpoint(["R3", "1", "COMPACT_INSERT"])
        self.assertEqual(netlabels.label_name(label_at(root, endpoint)[0]), "COMPACT_INSERT")

    def test_compact_existing_effects_without_justify_is_repaired_idempotently(self) -> None:
        source = " ".join(self.schematic.read_text(encoding="utf-8").splitlines())
        root = netlabels.parse(source)
        requests, errors = netlabels.normalize_batch([["R1", "1", "ignored"]])
        self.assertFalse(errors)
        endpoint = netlabels.resolve_endpoint(
            requests[0], netlabels.find_components(root), netlabels.lib_definitions(root)
        )
        label = netlabels.indexed_nodes(root, "label")[(endpoint.x, endpoint.y)][0]
        effects = label.child("effects")
        self.assertIsNotNone(effects)
        justify = effects.child("justify")
        self.assertIsNotNone(justify)
        source = netlabels.apply_patches(source, [netlabels.Patch(justify.start, justify.end, "")])
        self.schematic.write_text(source, encoding="utf-8", newline="")
        self.run_kicad_cli(
            "sch", "export", "netlist", "--format", "kicadxml", "--output", self.work / "compact-before.xml", self.schematic
        )
        root = read_document(self.schematic)
        label = netlabels.indexed_nodes(root, "label")[(endpoint.x, endpoint.y)][0]
        self.assertEqual(netlabels.label_justify(label), ())
        compact_before = self.schematic.read_text(encoding="utf-8")
        self.assertNotIn("\n", compact_before)
        effects = label.child("effects")
        desired_justify = netlabels.label_orientation("local", endpoint.direction)[1]
        rendered_justify = f" (justify {' '.join(desired_justify)})"
        expected = compact_before[:effects.end - 1] + rendered_justify + compact_before[effects.end - 1:]
        operation = [["R1", "1", netlabels.label_name(label)]]
        completed, result = self.run_tool(operation)
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(result, {"ok": True, "changed": 1, "unchanged": 0, "removed_nc": 0})
        self.assertEqual(self.schematic.read_text(encoding="utf-8"), expected)
        repaired = read_document(self.schematic)
        repaired_label = netlabels.indexed_nodes(repaired, "label")[(endpoint.x, endpoint.y)][0]
        self.assertEqual(netlabels.label_justify(repaired_label), desired_justify)
        self.run_kicad_cli(
            "sch", "export", "netlist", "--format", "kicadxml", "--output", self.work / "compact-after.xml", self.schematic
        )
        digest = hashlib.sha256(self.schematic.read_bytes()).hexdigest()
        repeated, again = self.run_tool(operation)
        self.assertEqual(repeated.returncode, 0)
        self.assertEqual(again, {"ok": True, "changed": 0, "unchanged": 1, "removed_nc": 0})
        self.assertEqual(hashlib.sha256(self.schematic.read_bytes()).hexdigest(), digest)

    def test_compact_existing_label_without_effects_is_repaired_idempotently(self) -> None:
        source = " ".join(self.schematic.read_text(encoding="utf-8").splitlines())
        root = netlabels.parse(source)
        requests, errors = netlabels.normalize_batch([["R1", "1", "ORACLE_TOP"]])
        self.assertFalse(errors)
        endpoint = netlabels.resolve_endpoint(
            requests[0], netlabels.find_components(root), netlabels.lib_definitions(root)
        )
        label = netlabels.indexed_nodes(root, "label")[(endpoint.x, endpoint.y)][0]
        effects = label.child("effects")
        self.assertIsNotNone(effects)
        source = netlabels.apply_patches(source, [netlabels.Patch(effects.start, effects.end, "")])
        self.schematic.write_text(source, encoding="utf-8", newline="")
        self.run_kicad_cli(
            "sch", "export", "netlist", "--format", "kicadxml", "--output", self.work / "compact-no-effects-before.xml", self.schematic
        )
        root = read_document(self.schematic)
        label = netlabels.indexed_nodes(root, "label")[(endpoint.x, endpoint.y)][0]
        self.assertIsNone(label.child("effects"))
        compact_before = self.schematic.read_text(encoding="utf-8")
        self.assertNotIn("\n", compact_before)
        at = label.child("at")
        desired_justify = netlabels.label_orientation("local", endpoint.direction)[1]
        rendered_effects = (
            f" (effects (font (size 1.27 1.27)) (justify {' '.join(desired_justify)}))"
        )
        expected = compact_before[:at.end] + rendered_effects + compact_before[at.end:]
        completed, result = self.run_tool([["R1", "1", "ORACLE_TOP"]])
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(result, {"ok": True, "changed": 1, "unchanged": 0, "removed_nc": 0})
        self.assertEqual(self.schematic.read_text(encoding="utf-8"), expected)
        repaired = read_document(self.schematic)
        repaired_label = netlabels.indexed_nodes(repaired, "label")[(endpoint.x, endpoint.y)][0]
        self.assertEqual(netlabels.label_justify(repaired_label), desired_justify)
        self.run_kicad_cli(
            "sch", "export", "netlist", "--format", "kicadxml", "--output", self.work / "compact-no-effects-after.xml", self.schematic
        )
        digest = hashlib.sha256(self.schematic.read_bytes()).hexdigest()
        repeated, again = self.run_tool([["R1", "1", "ORACLE_TOP"]])
        self.assertEqual(repeated.returncode, 0)
        self.assertEqual(again, {"ok": True, "changed": 0, "unchanged": 1, "removed_nc": 0})
        self.assertEqual(hashlib.sha256(self.schematic.read_bytes()).hexdigest(), digest)

    def test_compact_root_local_to_global_conversion_is_valid(self) -> None:
        self.schematic.write_text(" ".join(self.schematic.read_text(encoding="utf-8").splitlines()), encoding="utf-8", newline="")
        completed, result = self.run_tool([["R1", "1", "COMPACT_PROMOTED", "g"]])
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(result["changed"], 1)
        endpoint = self.endpoint(["R1", "1", "ignored"])
        label = label_at(read_document(self.schematic), endpoint)[0]
        self.assertEqual((label.head, netlabels.label_name(label)), ("global_label", "COMPACT_PROMOTED"))
        netlist = self.work / "compact.net"
        self.run_kicad_cli(
            "sch", "export", "netlist", "--format", "kicadsexpr", "--output", netlist, self.schematic
        )

    def test_update_conversion_and_idempotency_preserve_uuid(self) -> None:
        before = read_document(self.schematic)
        local_endpoint = self.endpoint(["R1", "1", "ignored"])
        global_endpoint = self.endpoint(["J1", "1", "ignored"])
        local_uuid = netlabels.node_value(label_at(before, local_endpoint)[0].child("uuid"), 1)
        global_uuid = netlabels.node_value(label_at(before, global_endpoint)[0].child("uuid"), 1)
        batch = [["R1", "1", "PROMOTED", "g"], ["J1", "1", "LOCALIZED"]]
        completed, result = self.run_tool(batch)
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(result, {"ok": True, "changed": 2, "unchanged": 0, "removed_nc": 0})
        after = read_document(self.schematic)
        promoted = label_at(after, local_endpoint)[0]
        localized = label_at(after, global_endpoint)[0]
        self.assertEqual(promoted.head, "global_label")
        self.assertEqual(localized.head, "label")
        self.assertEqual(netlabels.node_value(promoted.child("uuid"), 1), local_uuid)
        self.assertEqual(netlabels.node_value(localized.child("uuid"), 1), global_uuid)
        self.assertEqual(netlabels.node_value(promoted.child("shape"), 1), "passive")
        self.assertIsNone(localized.child("shape"))
        self.assertFalse(localized.children("property"))
        heads = [node.head for node in after.children() if node.head in {"label", "global_label"}]
        self.assertEqual(heads, sorted(heads, key=lambda head: 0 if head == "label" else 1))
        for head in ("label", "global_label"):
            uuids = [netlabels.node_value(node.child("uuid"), 1) for node in after.children(head)]
            self.assertEqual(uuids, sorted(uuids))
        digest = hashlib.sha256(self.schematic.read_bytes()).hexdigest()
        second, repeated = self.run_tool(batch)
        self.assertEqual(second.returncode, 0)
        self.assertEqual(repeated, {"ok": True, "changed": 0, "unchanged": 2, "removed_nc": 0})
        self.assertEqual(hashlib.sha256(self.schematic.read_bytes()).hexdigest(), digest)

    def test_global_conversion_rejects_any_noncanonical_global_feature(self) -> None:
        source = self.schematic.read_text(encoding="utf-8")
        source = source.replace('(shape bidirectional)\n\t\t(at 54.61 87.63 0)', '(shape bidirectional)\n\t\t(fields_autoplaced)\n\t\t(at 54.61 87.63 0)', 1)
        self.schematic.write_text(source, encoding="utf-8", newline="")
        original = self.schematic.read_bytes()
        completed, result = self.run_tool([["J1", "1", "UNSAFE"]])
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(result["errors"][0]["code"], "unsupported_label_features")
        self.assertEqual(self.schematic.read_bytes(), original)

    def test_global_conversion_rejects_duplicate_shape_without_writing(self) -> None:
        source = self.schematic.read_text(encoding="utf-8")
        source = source.replace(
            '(shape bidirectional)\n\t\t(at 54.61 87.63 0)',
            '(shape bidirectional)\n\t\t(shape passive)\n\t\t(at 54.61 87.63 0)',
            1,
        )
        self.schematic.write_text(source, encoding="utf-8", newline="")
        self.run_kicad_cli(
            "sch", "export", "netlist", "--format", "kicadxml", "--output", self.work / "duplicate-shape.xml", self.schematic
        )
        original = self.schematic.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        completed, result = self.run_tool([["J1", "1", "MUST_NOT_CONVERT"]])
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(result["errors"][0]["code"], "unsupported_label_features")
        self.assertEqual(self.schematic.read_bytes(), original)
        self.assertEqual(hashlib.sha256(self.schematic.read_bytes()).hexdigest(), digest)

    def test_global_update_preserves_shape_and_properties(self) -> None:
        endpoint = self.endpoint(["J1", "3", "ignored"])
        before = read_document(self.schematic)
        label = label_at(before, endpoint)[0]
        uuid_before = netlabels.node_value(label.child("uuid"), 1)
        shape_before = netlabels.node_value(label.child("shape"), 1)
        property_before = self.schematic.read_text(encoding="utf-8")[label.child("property").start:label.child("property").end]
        completed, result = self.run_tool([["J1", "3", "PRESERVED", "g"]])
        self.assertEqual(completed.returncode, 0)
        self.assertTrue(result["ok"])
        after = label_at(read_document(self.schematic), endpoint)[0]
        self.assertEqual(netlabels.node_value(after.child("uuid"), 1), uuid_before)
        self.assertEqual(netlabels.node_value(after.child("shape"), 1), shape_before)
        after_source = self.schematic.read_text(encoding="utf-8")
        self.assertEqual(after_source[after.child("property").start:after.child("property").end], property_before)

    def test_global_update_preserves_each_supported_shape(self) -> None:
        marker = '(global_label "ORACLE_GLOBAL_W"\n\t\t(shape bidirectional)'
        for shape in ("input", "output", "bidirectional", "tri_state", "passive", "dot", "round", "diamond", "rectangle"):
            with self.subTest(shape=shape):
                shutil.copyfile(FIXTURE, self.schematic)
                self.schematic.write_text(
                    self.schematic.read_text(encoding="utf-8").replace(marker, marker.replace("bidirectional", shape), 1),
                    encoding="utf-8",
                    newline="",
                )
                completed, result = self.run_tool([["J1", "3", f"SHAPE_{shape}", "g"]])
                self.assertEqual(completed.returncode, 0)
                self.assertTrue(result["ok"])
                endpoint = self.endpoint(["J1", "3", "ignored"])
                label = label_at(read_document(self.schematic), endpoint)[0]
                self.assertEqual(netlabels.node_value(label.child("shape"), 1), shape)

        shutil.copyfile(FIXTURE, self.schematic)
        source = self.schematic.read_text(encoding="utf-8").replace('(at 54.61 87.63 0)\n\t\t\t(hide yes)', '(at 54.61 87.64 0)\n\t\t\t(hide yes)', 1)
        self.schematic.write_text(source, encoding="utf-8", newline="")
        original = self.schematic.read_bytes()
        completed, result = self.run_tool([["J1", "1", "UNSAFE"]])
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(result["errors"][0]["code"], "unsupported_label_features")
        self.assertEqual(self.schematic.read_bytes(), original)

    def test_realistic_twenty_pin_connector_batch_is_idempotent(self) -> None:
        batch = [
            ["J1", str(pin), "DENSE_6_7" if pin in (6, 7) else f"DENSE_{pin}"]
            for pin in range(1, 21)
        ]
        completed, result = self.run_tool(batch)
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(result, {"ok": True, "changed": 20, "unchanged": 0, "removed_nc": 0})
        digest = hashlib.sha256(self.schematic.read_bytes()).hexdigest()
        repeated, again = self.run_tool(batch)
        self.assertEqual(repeated.returncode, 0)
        self.assertEqual(again, {"ok": True, "changed": 0, "unchanged": 20, "removed_nc": 0})
        self.assertEqual(hashlib.sha256(self.schematic.read_bytes()).hexdigest(), digest)

        output = self.work / "dense-artifacts"
        output.mkdir()
        netlist = output / "dense.xml"
        svg_directory = output / "svg"
        erc_report = output / "dense.erc.json"
        self.run_kicad_cli(
            "sch", "export", "netlist", "--format", "kicadxml", "--output", netlist, self.schematic
        )
        self.run_kicad_cli(
            "sch", "export", "svg", "--black-and-white", "--exclude-drawing-sheet", "--output", svg_directory, self.schematic
        )
        self.run_kicad_cli(
            "sch", "erc", "--format", "json", "--severity-all", "--output", erc_report, self.schematic
        )
        membership = net_membership(netlist)
        expected = {
            ("J1", str(pin)): f"/{'DENSE_6_7' if pin in (6, 7) else f'DENSE_{pin}'}"
            for pin in range(1, 21)
        }
        self.assertEqual({target: membership[target] for target in expected}, expected)
        svg_text = "\n".join(path.read_text(encoding="utf-8") for path in svg_directory.glob("*.svg"))
        for name in set(operation[2] for operation in batch):
            self.assertIn(name, svg_text)
        erc = json.loads(erc_report.read_text(encoding="utf-8"))
        violations = [
            violation
            for sheet in erc.get("sheets", [])
            for violation in sheet.get("violations", [])
        ]
        self.assertNotIn("multiple_net_names", {violation.get("type") for violation in violations})
        self.assertFalse(
            any(
                "Symbol J1 Pin" in item.get("description", "")
                for violation in violations
                if violation.get("type") == "pin_not_connected"
                for item in violation.get("items", [])
            )
        )

    def test_error_is_atomic_and_errors_are_collected(self) -> None:
        before = self.schematic.read_bytes()
        completed, result = self.run_tool([["R3", 1, "INVALID"], ["MISSING", "99", "NOPE"], ["U1", "x", "NOPE"]])
        self.assertNotEqual(completed.returncode, 0)
        self.assertFalse(result["ok"])
        self.assertEqual([error["code"] for error in result["errors"]], ["invalid_operation", "component_not_found", "pin_not_found"])
        self.assertEqual(self.schematic.read_bytes(), before)
        duplicate, duplicate_result = self.run_tool([["R3", "1", "A"], ["R3", "1", "B", 1]])
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertEqual([error["code"] for error in duplicate_result["errors"]], ["duplicate_target", "duplicate_target"])
        self.assertEqual(self.schematic.read_bytes(), before)

    def test_input_errors_survive_a_global_file_error(self) -> None:
        missing = self.work / "missing.kicad_sch"
        completed, result = self.run_tool([["R3", 1, "INVALID"], ["R3", "1", "VALID"]], path=missing)
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(
            [error["code"] for error in result["errors"]],
            ["invalid_operation", "schematic_not_found"],
        )

    def test_saved_kicad10_negative_fixture_reports_anchor_conflicts_atomically(self) -> None:
        shutil.copyfile(NEGATIVE_FIXTURE, self.schematic)
        before = self.schematic.read_bytes()
        completed, result = self.run_tool([["J1", "19", "RESOLVE"], ["J1", "20", "RESOLVE"]])
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual([error["code"] for error in result["errors"]], ["multiple_labels_at_pin", "multiple_no_connects_at_pin"])
        self.assertEqual(self.schematic.read_bytes(), before)

    def test_unsupported_version_and_lossy_global_conversion_leave_bytes_unchanged(self) -> None:
        changed = self.schematic.read_bytes().replace(b"(version 20260306)", b"(version 20991231)", 1)
        self.schematic.write_bytes(changed)
        completed, result = self.run_tool([["R3", "1", "NOPE"]])
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(result["errors"], [{"code": "unsupported_format_version"}])
        self.assertEqual(self.schematic.read_bytes(), changed)
        shutil.copyfile(FIXTURE, self.schematic)
        source = self.schematic.read_text(encoding="utf-8")
        source = source.replace(
            '(property "Intersheetrefs" "${INTERSHEET_REFS}"',
            '(property "CustomProperty" "must-survive"',
            1,
        )
        self.schematic.write_text(source, encoding="utf-8", newline="")
        before = self.schematic.read_bytes()
        completed, result = self.run_tool([["J1", "1", "LOSSY"]])
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(result["errors"][0]["code"], "unsupported_label_features")
        self.assertEqual(self.schematic.read_bytes(), before)

    def test_concurrent_change_is_detected_before_write(self) -> None:
        requests, errors = netlabels.normalize_batch([["R3", "1", "CONCURRENT"]])
        self.assertFalse(errors)

        def mutate_source() -> None:
            self.schematic.write_bytes(self.schematic.read_bytes() + b"\n")

        with self.assertRaisesRegex(netlabels.ToolError, "source_changed"):
            netlabels.apply_to_path(self.schematic, requests, before_commit=mutate_source)
        self.assertTrue(self.schematic.read_bytes().endswith(b"\n"))

        shutil.copyfile(FIXTURE, self.schematic)

        def delete_source() -> None:
            self.schematic.unlink()

        with self.assertRaisesRegex(netlabels.ToolError, "source_changed"):
            netlabels.apply_to_path(self.schematic, requests, before_commit=delete_source)

        shutil.copyfile(FIXTURE, self.schematic)
        os.chmod(self.schematic, 0o640)

        def change_metadata() -> None:
            os.chmod(self.schematic, 0o600)

        with self.assertRaisesRegex(netlabels.ToolError, "source_changed"):
            netlabels.apply_to_path(self.schematic, requests, before_commit=change_metadata)
        self.assertEqual(self.schematic.stat().st_mode & 0o777, 0o600)

    def test_prepared_replacement_tampering_is_rejected(self) -> None:
        requests, errors = netlabels.normalize_batch([["R3", "1", "TAMPERED"]])
        self.assertFalse(errors)
        before = self.schematic.read_bytes()

        def tamper() -> None:
            prepared = list(self.work.glob(".fixture.kicad_sch.*"))
            self.assertEqual(len(prepared), 1)
            prepared[0].write_bytes(b"attacker-controlled\n")

        with self.assertRaisesRegex(netlabels.ToolError, "write_failed"):
            netlabels.apply_to_path(self.schematic, requests, before_commit=tamper)
        self.assertEqual(self.schematic.read_bytes(), before)
        self.assertFalse(list(self.work.glob(".fixture.kicad_sch.*")))

    def test_cleanup_failure_never_masks_the_stable_json_error(self) -> None:
        requests, errors = netlabels.normalize_batch([["R3", "1", "CLEANUP"]])
        self.assertFalse(errors)
        original_replace = netlabels.replace_prepared
        original_unlink = netlabels.os.unlink

        def fail_replace(location, temporary_name) -> None:
            raise netlabels.ToolError("write_failed")

        def fail_unlink(*arguments, **keywords) -> None:
            raise PermissionError("cleanup denied")

        netlabels.replace_prepared = fail_replace
        netlabels.os.unlink = fail_unlink
        output = io.StringIO()
        try:
            with contextlib.redirect_stdout(output):
                exit_code = netlabels.main([str(self.schematic), json.dumps([["R3", "1", "CLEANUP"]])])
        finally:
            netlabels.replace_prepared = original_replace
            netlabels.os.unlink = original_unlink
        self.assertEqual(exit_code, 1)
        self.assertEqual(json.loads(output.getvalue()), {"ok": False, "errors": [{"code": "write_failed"}]})
        residual = list(self.work.glob(".fixture.kicad_sch.*"))
        self.assertEqual(len(residual), 1)
        self.assertEqual(residual[0].stat().st_mode & 0o777, 0)
        residual[0].chmod(0o600)
        residual[0].unlink()

    @unittest.skipUnless(sys.platform == "darwin", "macOS ACL support is required")
    def test_acl_cleanup_denial_still_emits_json_and_restricts_residue(self) -> None:
        parent = self.work / "cleanup-denied"
        parent.mkdir()
        schematic = parent / "fixture.kicad_sch"
        shutil.copyfile(FIXTURE, schematic)
        before = schematic.read_bytes()
        subprocess.run(["/bin/chmod", "+a", "everyone deny delete_child", str(parent)], check=True)
        try:
            completed, result = self.run_tool([["R3", "1", "DENIED"]], path=schematic)
            self.assertNotEqual(completed.returncode, 0)
            self.assertEqual(result, {"ok": False, "errors": [{"code": "write_failed"}]})
            self.assertEqual(completed.stderr, "")
            self.assertEqual(schematic.read_bytes(), before)
            residual = list(parent.glob(".fixture.kicad_sch.*"))
            self.assertEqual(len(residual), 1)
            self.assertEqual(residual[0].stat().st_mode & 0o777, 0)
        finally:
            subprocess.run(["/bin/chmod", "-N", str(parent)], check=True)
            for path in parent.glob(".fixture.kicad_sch.*"):
                path.chmod(0o600)
                path.unlink()

    def test_parent_directory_replacement_discards_the_prepared_file(self) -> None:
        parent = self.work / "transaction-parent"
        parent.mkdir()
        schematic = parent / "fixture.kicad_sch"
        shutil.copyfile(FIXTURE, schematic)
        before = schematic.read_bytes()
        requests, errors = netlabels.normalize_batch([["R3", "1", "RENAMED_PARENT"]])
        self.assertFalse(errors)

        def replace_parent() -> None:
            moved = self.work / "transaction-parent-moved"
            parent.rename(moved)
            replacement = self.work / "replacement-parent"
            replacement.mkdir()
            parent.symlink_to(replacement, target_is_directory=True)

        with self.assertRaisesRegex(netlabels.ToolError, "source_changed"):
            netlabels.apply_to_path(schematic, requests, before_commit=replace_parent)
        moved = self.work / "transaction-parent-moved"
        self.assertEqual((moved / "fixture.kicad_sch").read_bytes(), before)
        self.assertFalse(list(moved.glob(".fixture.kicad_sch.*")))

    def test_directory_fsync_failure_after_replace_remains_a_success(self) -> None:
        original_fsync = netlabels.os.fsync
        calls = 0

        def fail_second_fsync(descriptor: int) -> None:
            nonlocal calls
            calls += 1
            if calls == 3:
                raise OSError("directory fsync unavailable")
            original_fsync(descriptor)

        netlabels.os.fsync = fail_second_fsync
        try:
            requests, errors = netlabels.normalize_batch([["R3", "1", "DURABLE"]])
            self.assertFalse(errors)
            result = netlabels.apply_to_path(self.schematic, requests)
        finally:
            netlabels.os.fsync = original_fsync
        self.assertTrue(result["ok"])
        self.assertIn("DURABLE", self.schematic.read_text(encoding="utf-8"))

    def test_atomic_write_preserves_permissions(self) -> None:
        os.chmod(self.schematic, 0o640)
        completed, result = self.run_tool([["R3", "1", "PERMISSIONS"]])
        self.assertEqual(completed.returncode, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(self.schematic.stat().st_mode & 0o777, 0o640)

    def test_symlink_source_is_rejected_without_replacing_the_link(self) -> None:
        target = self.work / "target.kicad_sch"
        shutil.copyfile(FIXTURE, target)
        link = self.work / "link.kicad_sch"
        link.symlink_to(target)
        target_before = target.read_bytes()
        completed, result = self.run_tool([["R3", "1", "SYMLINK"]], path=link)
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(result["errors"], [{"code": "symlink_unsupported"}])
        self.assertTrue(link.is_symlink())
        self.assertEqual(target.read_bytes(), target_before)

    @unittest.skipUnless(sys.platform == "darwin" and Path("/usr/bin/xattr").is_file(), "macOS xattr support is required")
    def test_atomic_write_preserves_macos_extended_metadata(self) -> None:
        attribute = "com.codex.netlabels-test"
        subprocess.run(["/usr/bin/xattr", "-w", attribute, "preserve-me", str(self.schematic)], check=True)
        user = subprocess.run(["/usr/bin/id", "-un"], capture_output=True, text=True, check=True).stdout.strip()
        subprocess.run(["/bin/chmod", "+a", f"user:{user} allow read,write,append", str(self.schematic)], check=True)
        before_acl = subprocess.run(
            ["/bin/ls", "-le", str(self.schematic)], capture_output=True, text=True, check=True
        ).stdout.splitlines()[1:]
        completed, result = self.run_tool([["R3", "1", "XATTR"]])
        self.assertEqual(completed.returncode, 0)
        self.assertTrue(result["ok"])
        value = subprocess.run(["/usr/bin/xattr", "-p", attribute, str(self.schematic)], capture_output=True, check=True).stdout
        self.assertEqual(value.rstrip(b"\n"), b"preserve-me")
        after_acl = subprocess.run(
            ["/bin/ls", "-le", str(self.schematic)], capture_output=True, text=True, check=True
        ).stdout.splitlines()[1:]
        self.assertEqual(after_acl, before_acl)

    @unittest.skipUnless(sys.platform == "darwin", "macOS ACL support is required")
    def test_atomic_write_does_not_inherit_an_acl_absent_from_source(self) -> None:
        parent = self.work / "acl-parent"
        parent.mkdir()
        schematic = parent / "fixture.kicad_sch"
        shutil.copyfile(FIXTURE, schematic)
        os.chmod(schematic, 0o600)
        subprocess.run(["/bin/chmod", "+a", "everyone allow write,file_inherit", str(parent)], check=True)
        before_acl = subprocess.run(["/bin/ls", "-le", str(schematic)], capture_output=True, text=True, check=True).stdout.splitlines()[1:]
        completed, result = self.run_tool([["R3", "1", "ACL"]], path=schematic)
        self.assertEqual(completed.returncode, 0)
        self.assertTrue(result["ok"])
        after_acl = subprocess.run(["/bin/ls", "-le", str(schematic)], capture_output=True, text=True, check=True).stdout.splitlines()[1:]
        self.assertEqual(before_acl, [])
        self.assertEqual(after_acl, before_acl)

    def test_crlf_source_keeps_its_line_ending_style(self) -> None:
        self.schematic.write_bytes(self.schematic.read_bytes().replace(b"\n", b"\r\n"))
        completed, result = self.run_tool([["R3", "1", "CRLF"]])
        self.assertEqual(completed.returncode, 0)
        self.assertTrue(result["ok"])
        self.assertNotRegex(self.schematic.read_bytes().decode("utf-8"), r"(?<!\r)\n")

    def test_compact_node_removal_does_not_consume_adjacent_siblings(self) -> None:
        source = '(kicad_sch (version 20260306) (no_connect (at 1 2) (uuid "x")) (sheet_instances (path "/" (page "1"))))'
        root = netlabels.parse(source)
        marker = root.child("no_connect")
        self.assertIsNotNone(marker)
        start, end = netlabels.removable_span(source, marker)
        self.assertEqual(source[start:end], source[marker.start:marker.end])

    def test_textually_equivalent_coordinates_match_the_existing_anchor(self) -> None:
        source = self.schematic.read_text(encoding="utf-8")
        marker = '(label "ORACLE_TOP"\n\t\t(at 59.69 55.88 90)'
        equivalent = '(label "ORACLE_TOP"\n\t\t(at 59.69000000000005 55.8799999999999 90)'
        self.assertEqual(source.count(marker), 1)
        self.schematic.write_text(source.replace(marker, equivalent, 1), encoding="utf-8", newline="")
        before = self.schematic.read_bytes()
        completed, result = self.run_tool([["R1", "1", "ORACLE_TOP"]])
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(result, {"ok": True, "changed": 0, "unchanged": 1, "removed_nc": 0})
        self.assertEqual(self.schematic.read_bytes(), before)

    def test_label_name_update_preserves_noisy_coordinate_tokens(self) -> None:
        source = self.schematic.read_text(encoding="utf-8")
        marker = '(label "ORACLE_TOP"\n\t\t(at 59.69 55.88 90)'
        noisy = '(label "ORACLE_TOP"\n\t\t(at 59.69000000000005 55.8799999999999 90)'
        self.assertEqual(source.count(marker), 1)
        source = source.replace(marker, noisy, 1)
        self.schematic.write_text(source, encoding="utf-8", newline="")
        expected = source.replace('"ORACLE_TOP"', '"RENAMED_NOISY"', 1)

        completed, result = self.run_tool([["R1", "1", "RENAMED_NOISY"]])

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(result, {"ok": True, "changed": 1, "unchanged": 0, "removed_nc": 0})
        self.assertEqual(self.schematic.read_text(encoding="utf-8"), expected)
        self.assertIn("(at 59.69000000000005 55.8799999999999 90)", expected)

    def test_off_grid_coordinate_beyond_tolerance_is_atomic(self) -> None:
        source = self.schematic.read_text(encoding="utf-8")
        marker = '(label "ORACLE_TOP"\n\t\t(at 59.69 55.88 90)'
        off_grid = '(label "ORACLE_TOP"\n\t\t(at 59.6900000011 55.88 90)'
        self.assertEqual(source.count(marker), 1)
        self.schematic.write_text(source.replace(marker, off_grid, 1), encoding="utf-8", newline="")
        before = self.schematic.read_bytes()

        completed, result = self.run_tool([["R1", "1", "ORACLE_TOP"]])

        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(result, {"ok": False, "errors": [{"code": "unsupported_coordinate"}]})
        self.assertEqual(self.schematic.read_bytes(), before)

    def test_canonical_and_noisy_anchor_collision_fails_atomically(self) -> None:
        source = self.schematic.read_text(encoding="utf-8")
        marker = '\t(label "ORACLE_TOP"\n'
        duplicate = '''\t(label "NOISY_DUPLICATE"
\t\t(at 59.69000000000005 55.8799999999999 90)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t\t(justify left bottom)
\t\t)
\t\t(uuid "b6bccaa6-1951-4202-8da2-6b0c91714e1a")
\t)
'''
        self.assertEqual(source.count(marker), 1)
        self.schematic.write_text(source.replace(marker, duplicate + marker, 1), encoding="utf-8", newline="")
        before = self.schematic.read_bytes()

        completed, result = self.run_tool([["R1", "1", "ORACLE_TOP"]])

        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(result["errors"][0]["code"], "multiple_labels_at_pin")
        self.assertEqual(self.schematic.read_bytes(), before)

    def test_noisy_component_coordinate_allows_creation_and_cli_exports(self) -> None:
        source = self.schematic.read_text(encoding="utf-8")
        marker = '(lib_id "Device:R")\n\t\t(at 119.38 59.69 0)\n\t\t(unit 1)'
        noisy = '(lib_id "Device:R")\n\t\t(at 119.3799999999999 59.69000000000005 0)\n\t\t(unit 1)'
        self.assertEqual(source.count(marker), 1)
        self.schematic.write_text(source.replace(marker, noisy, 1), encoding="utf-8", newline="")

        completed, result = self.run_tool([["R3", "1", "NOISY_COMPONENT"]])

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(result, {"ok": True, "changed": 1, "unchanged": 0, "removed_nc": 0})
        self.assertIn(noisy, self.schematic.read_text(encoding="utf-8"))
        digest = hashlib.sha256(self.schematic.read_bytes()).hexdigest()
        repeated, again = self.run_tool([["R3", "1", "NOISY_COMPONENT"]])
        self.assertEqual(repeated.returncode, 0)
        self.assertEqual(again, {"ok": True, "changed": 0, "unchanged": 1, "removed_nc": 0})
        self.assertEqual(hashlib.sha256(self.schematic.read_bytes()).hexdigest(), digest)

        output = self.work / "noisy-artifacts"
        output.mkdir()
        netlist = output / "noisy.xml"
        self.run_kicad_cli(
            "sch", "export", "netlist", "--format", "kicadxml", "--output", netlist, self.schematic
        )
        self.assertEqual(net_membership(netlist)[("R3", "1")], "/NOISY_COMPONENT")
        self.run_kicad_cli(
            "sch", "export", "svg", "--black-and-white", "--exclude-drawing-sheet",
            "--output", output / "svg", self.schematic,
        )
        svg_text = "\n".join(path.read_text(encoding="utf-8") for path in (output / "svg").glob("*.svg"))
        self.assertIn("NOISY_COMPONENT", svg_text)

    def test_embedded_symbol_inheritance_missing_base_and_cycle(self) -> None:
        def schematic_with(definitions: str, lib_id: str = "Test:Derived") -> str:
            return f'''(kicad_sch
  (version 20260306)
  (uuid "root")
  (lib_symbols
    {definitions})
  (symbol
    (lib_id "{lib_id}")
    (at 100 100 0)
    (unit 1)
    (body_style 1)
    (property "Reference" "X1")))'''

        base = '''(symbol "Test:Base"
      (symbol "Base_1_1"
        (pin passive line
          (at 10 0 180)
          (number "A"))))'''
        intermediate = '(symbol "Test:Intermediate" (extends "Base"))'
        derived = '(symbol "Test:Derived" (extends "Intermediate"))'
        requests, errors = netlabels.normalize_batch([["X1", "A", "INHERITED"]])
        self.assertFalse(errors)

        inherited_source = schematic_with(f"{base}\n    {intermediate}\n    {derived}")
        inherited = netlabels.parse(inherited_source)
        endpoint = netlabels.resolve_endpoint(
            requests[0], netlabels.find_components(inherited), netlabels.lib_definitions(inherited)
        )
        self.assertEqual((endpoint.x, endpoint.y, endpoint.direction), (1100000, 1000000, "E"))
        inherited_path = self.work / "relative-extends.kicad_sch"
        inherited_path.write_text(inherited_source, encoding="utf-8", newline="")
        self.run_kicad_cli(
            "sch", "export", "netlist", "--format", "kicadxml", "--output", self.work / "relative-extends.xml", inherited_path
        )

        missing = netlabels.parse(
            schematic_with('(symbol "Test:Derived" (extends "Missing"))')
        )
        with self.assertRaises(netlabels.ToolError) as missing_error:
            netlabels.resolve_endpoint(
                requests[0], netlabels.find_components(missing), netlabels.lib_definitions(missing)
            )
        self.assertEqual(missing_error.exception.code, "missing_symbol_definition")

        cycle = netlabels.parse(
            schematic_with(
                '''(symbol "Test:Derived" (extends "Cycle"))
    (symbol "Test:Cycle" (extends "Derived"))'''
            )
        )
        with self.assertRaises(netlabels.ToolError) as cycle_error:
            netlabels.resolve_endpoint(
                requests[0], netlabels.find_components(cycle), netlabels.lib_definitions(cycle)
            )
        self.assertEqual(cycle_error.exception.code, "symbol_inheritance_cycle")

    def test_ambiguous_multi_unit_pin_requires_an_explicit_unit(self) -> None:
        source = '''(kicad_sch
  (version 20260306)
  (uuid "root")
  (lib_symbols
    (symbol "Test:Multi"
      (symbol "Multi_1_1"
        (pin passive line (at 10 0 180) (number "A")))
      (symbol "Multi_2_1"
        (pin passive line (at -10 0 0) (number "A")))))
  (symbol
    (lib_id "Test:Multi") (at 100 100 0) (unit 1) (body_style 1)
    (property "Reference" "U1"))
  (symbol
    (lib_id "Test:Multi") (at 200 100 0) (unit 2) (body_style 1)
    (property "Reference" "U1")))'''
        root = netlabels.parse(source)
        components = netlabels.find_components(root)
        definitions = netlabels.lib_definitions(root)
        requests, errors = netlabels.normalize_batch(
            [["U1", "A", "AMBIGUOUS"], ["U1", "A", "UNIT_ONE", 1], ["U1", "A", "UNIT_TWO", 2]]
        )
        self.assertFalse(errors)
        with self.assertRaises(netlabels.ToolError) as ambiguous_error:
            netlabels.resolve_endpoint(requests[0], components, definitions)
        self.assertEqual(ambiguous_error.exception.code, "ambiguous_pin")
        unit_one = netlabels.resolve_endpoint(requests[1], components, definitions)
        unit_two = netlabels.resolve_endpoint(requests[2], components, definitions)
        self.assertEqual((unit_one.x, unit_one.y, unit_one.direction), (1100000, 1000000, "E"))
        self.assertEqual((unit_two.x, unit_two.y, unit_two.direction), (1900000, 1000000, "W"))

    def test_root_and_hierarchical_instance_paths_are_distinguished(self) -> None:
        def schematic_with_path(path: str) -> str:
            return f'''(kicad_sch
  (version 20260306)
  (uuid "root")
  (lib_symbols (symbol "Test:Part"))
  (symbol
    (lib_id "Test:Part")
    (at 100 100 0)
    (unit 1)
    (body_style 1)
    (property "Reference" "X1")
    (instances
      (project ""
        (path "{path}" (reference "X1") (unit 1))))))'''

        for path in ("/", "/root"):
            with self.subTest(path=path):
                self.assertEqual(len(netlabels.find_components(netlabels.parse(schematic_with_path(path)))), 1)
        with self.assertRaises(netlabels.ToolError) as hierarchy_error:
            netlabels.find_components(netlabels.parse(schematic_with_path("/root/child")))
        self.assertEqual(hierarchy_error.exception.code, "hierarchical_instance_unsupported")

    def test_nonorthogonal_component_and_pin_geometry_are_rejected(self) -> None:
        def schematic_with_angles(component_angle: int, pin_angle: int) -> str:
            return f'''(kicad_sch
  (version 20260306)
  (uuid "root")
  (lib_symbols
    (symbol "Test:Part"
      (symbol "Part_1_1"
        (pin passive line (at 10 0 {pin_angle}) (number "A")))))
  (symbol
    (lib_id "Test:Part")
    (at 100 100 {component_angle})
    (unit 1)
    (body_style 1)
    (property "Reference" "X1")))'''

        with self.assertRaises(netlabels.ToolError) as component_error:
            netlabels.find_components(netlabels.parse(schematic_with_angles(45, 180)))
        self.assertEqual(component_error.exception.code, "unsupported_symbol_geometry")

        root = netlabels.parse(schematic_with_angles(0, 45))
        requests, errors = netlabels.normalize_batch([["X1", "A", "NONORTHOGONAL"]])
        self.assertFalse(errors)
        with self.assertRaises(netlabels.ToolError) as pin_error:
            netlabels.resolve_endpoint(
                requests[0], netlabels.find_components(root), netlabels.lib_definitions(root)
            )
        self.assertEqual(pin_error.exception.code, "unsupported_symbol_geometry")

    def test_multi_unit_resolution_and_exact_transform_oracle(self) -> None:
        root = read_document(self.schematic)
        components = netlabels.find_components(root)
        definitions = netlabels.lib_definitions(root)
        requests, errors = netlabels.normalize_batch([["U1", "1", "UNIT_ONE"], ["U1", "5", "UNIT_TWO"], ["U1", "1", "WRONG", 2]])
        self.assertFalse(errors)
        first = netlabels.resolve_endpoint(requests[0], components, definitions)
        second = netlabels.resolve_endpoint(requests[1], components, definitions)
        self.assertEqual((first.x, first.y, first.direction), (1231900, 1104900, "E"))
        self.assertEqual((second.x, second.y, second.direction), (1422400, 1079500, "W"))
        with self.assertRaisesRegex(netlabels.ToolError, "pin_not_found_in_unit"):
            netlabels.resolve_endpoint(requests[2], components, definitions)

    def test_rotations_and_mirrors_against_independent_manual_oracle(self) -> None:
        source = '''(kicad_sch
  (version 20260306)
  (uuid "root")
  (lib_symbols
    (symbol "Test:Card"
      (symbol "Card_1_1"
        (pin passive line (at 10 0 180) (length 1) (name "P" (effects (font (size 1 1)))) (number "A" (effects (font (size 1 1))))))
      (symbol "Card_2_1"
        (pin passive line (at 0 10 270) (length 1) (name "Q" (effects (font (size 1 1)))) (number "B" (effects (font (size 1 1))))))))
  (symbol (lib_id "Test:Card") (at 100 100 0) (unit 1) (body_style 1) (property "Reference" "A0"))
  (symbol (lib_id "Test:Card") (at 100 100 90) (unit 1) (body_style 1) (property "Reference" "A90"))
  (symbol (lib_id "Test:Card") (at 100 100 180) (unit 1) (body_style 1) (property "Reference" "A180"))
  (symbol (lib_id "Test:Card") (at 100 100 270) (unit 1) (body_style 1) (property "Reference" "A270"))
  (symbol (lib_id "Test:Card") (at 100 100 0) (mirror y) (unit 1) (body_style 1) (property "Reference" "MY"))
  (symbol (lib_id "Test:Card") (at 100 100 0) (mirror x) (unit 2) (body_style 1) (property "Reference" "MX"))
  (symbol (lib_id "Test:Card") (at 200 100 0) (unit 1) (body_style 1) (property "Reference" "DUP"))
  (symbol (lib_id "Test:Card") (at 220 100 0) (unit 1) (body_style 1) (property "Reference" "DUP")))'''
        root = netlabels.parse(source)
        components = netlabels.find_components(root)
        definitions = netlabels.lib_definitions(root)
        expected = {
            "A0": (1100000, 1000000, "E"),
            "A90": (1000000, 900000, "N"),
            "A180": (900000, 1000000, "W"),
            "A270": (1000000, 1100000, "S"),
            "MY": (900000, 1000000, "W"),
            "MX": (1000000, 1100000, "S"),
        }
        for reference, oracle in expected.items():
            pin = "B" if reference == "MX" else "A"
            requests, errors = netlabels.normalize_batch([[reference, pin, "X"]])
            self.assertFalse(errors)
            endpoint = netlabels.resolve_endpoint(requests[0], components, definitions)
            self.assertEqual((endpoint.x, endpoint.y, endpoint.direction), oracle)
        requests, errors = netlabels.normalize_batch([["DUP", "A", "X"]])
        self.assertFalse(errors)
        with self.assertRaisesRegex(netlabels.ToolError, "ambiguous_component"):
            netlabels.resolve_endpoint(requests[0], components, definitions)

    def run_kicad_cli(self, *arguments: object):
        self.assertTrue(
            KICAD_CLI.is_file() and os.access(KICAD_CLI, os.X_OK),
            f"mandatory KiCad CLI acceptance gate is unavailable: {KICAD_CLI}",
        )
        completed = subprocess.run(
            [str(KICAD_CLI), *(str(argument) for argument in arguments)],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return completed

    def test_kicad_cli_reads_and_renders_result(self) -> None:
        output = self.work / "artifacts"
        output.mkdir()
        before_xml = output / "before.xml"
        self.run_kicad_cli(
            "sch", "export", "netlist", "--format", "kicadxml", "--output", before_xml, self.schematic
        )
        before_nets = net_membership(before_xml)
        completed, result = self.run_tool([["R3", "1", "CLI_CHECK"], ["J1", "5", "CLI_GLOBAL", "g"], ["R4", "1", "CLI_NC"]])
        self.assertEqual(completed.returncode, 0)
        self.assertTrue(result["ok"])
        commands = [
            [str(KICAD_CLI), "sch", "export", "netlist", "--format", "kicadsexpr", "--output", str(output / "fixture.net"), str(self.schematic)],
            [str(KICAD_CLI), "sch", "export", "netlist", "--format", "kicadxml", "--output", str(output / "after.xml"), str(self.schematic)],
            [str(KICAD_CLI), "sch", "export", "svg", "--black-and-white", "--exclude-drawing-sheet", "--output", str(output / "svg"), str(self.schematic)],
            [str(KICAD_CLI), "sch", "erc", "--format", "json", "--severity-all", "--output", str(output / "fixture.erc.json"), str(self.schematic)],
        ]
        for command in commands:
            self.run_kicad_cli(*command[1:])
        self.assertTrue((output / "fixture.net").is_file())
        self.assertTrue(any((output / "svg").glob("*.svg")))
        self.assertTrue((output / "fixture.erc.json").is_file())
        after_nets = net_membership(output / "after.xml")
        targets = {("R3", "1"): "/CLI_CHECK", ("J1", "5"): "CLI_GLOBAL", ("R4", "1"): "/CLI_NC"}
        self.assertEqual({target: after_nets[target] for target in targets}, targets)
        self.assertEqual(
            {key: value for key, value in before_nets.items() if key not in targets},
            {key: value for key, value in after_nets.items() if key not in targets},
        )
        svg_text = "\n".join(path.read_text(encoding="utf-8") for path in (output / "svg").glob("*.svg"))
        for name in ("CLI_CHECK", "CLI_GLOBAL", "CLI_NC"):
            self.assertIn(name, svg_text)
        erc = json.loads((output / "fixture.erc.json").read_text(encoding="utf-8"))
        pin_not_connected = [
            item["description"]
            for sheet in erc.get("sheets", [])
            for violation in sheet.get("violations", [])
            if violation.get("type") == "pin_not_connected"
            for item in violation.get("items", [])
        ]
        self.assertFalse(any("Symbol R4 Pin 1" in description for description in pin_not_connected))


if __name__ == "__main__":
    unittest.main(verbosity=2)
