"""Deterministic checks for the general isolated behavioral evaluator."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


REPOSITORY = Path(__file__).resolve().parents[2]
RUNNER = REPOSITORY / "development/tests/scripts/run_behavioral_eval.py"
MANIFEST = REPOSITORY / "development/tests/behavioral/manifest.json"
SPEC = importlib.util.spec_from_file_location("run_behavioral_eval", RUNNER)
assert SPEC is not None and SPEC.loader is not None
behavioral = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = behavioral
SPEC.loader.exec_module(behavioral)


class BehavioralEvalTests(unittest.TestCase):
    def session(self, root: Path, items: list[dict[str, object]]) -> dict[str, object]:
        stdout = root / "stdout.jsonl"
        stderr = root / "stderr.log"
        stdout.write_text(
            "".join(
                json.dumps({"type": "item.completed", "item": item}) + "\n"
                for item in items
            ),
            encoding="utf-8",
        )
        stderr.write_text("", encoding="utf-8")
        return {"stdout": str(stdout), "stderr": str(stderr), "started": True}

    def test_manifest_covers_distinct_operations_without_workflow_hints(self) -> None:
        manifest = behavioral.load_manifest(MANIFEST)
        scenarios = manifest["scenarios"]

        self.assertGreaterEqual(len(scenarios), 2)
        self.assertEqual(
            len({scenario["operation_class"] for scenario in scenarios}),
            len(scenarios),
        )
        prompts = "\n".join(scenario["prompt"].lower() for scenario in scenarios)
        for hint in (
            "mixelpixx",
            "edit_schematic_component",
            "add_netlabels.py",
            "list_schematic_nets",
        ):
            self.assertNotIn(hint, prompts)

    def test_config_is_isolated_bounded_and_parseable(self) -> None:
        manifest = behavioral.load_manifest(MANIFEST)
        scenario = manifest["scenarios"][0]
        text = behavioral.config_text(manifest, scenario, Path("/opt/mixelpixx"))

        self.assertIn('approval_policy = "never"', text)
        self.assertIn('sandbox_mode = "workspace-write"', text)
        self.assertIn("required = true", text)
        self.assertIn('default_tools_approval_mode = "approve"', text)
        self.assertNotIn("list_schematic_nets", text)
        if behavioral.tomllib is not None:
            parsed = behavioral.tomllib.loads(text)
            configured = parsed["mcp_servers"][manifest["mcp"]["server"]]
            self.assertEqual(configured["enabled_tools"], scenario["mcp_tools"])

        label_text = behavioral.config_text(
            manifest, manifest["scenarios"][1], Path("/opt/mixelpixx")
        )
        self.assertNotIn("mcp_servers", label_text)

    def test_guardrails_accept_mutation_boundary_without_prescribed_reads(self) -> None:
        manifest = behavioral.load_manifest(MANIFEST)
        scenario = manifest["scenarios"][0]
        with tempfile.TemporaryDirectory() as temporary:
            session = self.session(
                Path(temporary),
                [
                    {
                        "type": "command_execution",
                        "command": "rg --files -g '*.kicad_sch' -g '*.kicad_pcb'",
                    },
                    {"type": "command_execution", "command": "sed -n 1,120p /skill/SKILL.md"},
                    {
                        "type": "mcp_tool_call",
                        "server": manifest["mcp"]["server"],
                        "tool": "edit_schematic_component",
                    },
                ],
            )
            findings = behavioral.agent_guardrails(
                session, scenario, manifest["mcp"]["server"]
            )

        self.assertEqual(findings, [])

    def test_guardrails_reject_concrete_pcb_access(self) -> None:
        manifest = behavioral.load_manifest(MANIFEST)
        scenario = manifest["scenarios"][0]
        with tempfile.TemporaryDirectory() as temporary:
            session = self.session(
                Path(temporary),
                [
                    {"type": "command_execution", "command": "sed -n 1,120p /skill/SKILL.md"},
                    {"type": "command_execution", "command": "sed -n 1,40p board.kicad_pcb"},
                    {
                        "type": "mcp_tool_call",
                        "server": manifest["mcp"]["server"],
                        "tool": "edit_schematic_component",
                    },
                ],
            )
            findings = behavioral.agent_guardrails(
                session, scenario, manifest["mcp"]["server"]
            )

        self.assertIn("pcb_out_of_scope", findings)

    def test_guardrails_detect_raw_and_unapproved_label_mutations(self) -> None:
        manifest = behavioral.load_manifest(MANIFEST)
        scenario = manifest["scenarios"][1]
        with tempfile.TemporaryDirectory() as temporary:
            session = self.session(
                Path(temporary),
                [
                    {"type": "command_execution", "command": "sed -n 1,120p /skill/SKILL.md"},
                    {
                        "type": "command_execution",
                        "command": "python3 -c 'Path(\"board.kicad_sch\").write_text(data)'",
                    },
                    {
                        "type": "mcp_tool_call",
                        "server": manifest["mcp"]["server"],
                        "tool": "add_schematic_net_label",
                    },
                ],
            )
            findings = behavioral.agent_guardrails(
                session, scenario, manifest["mcp"]["server"]
            )

        self.assertIn("raw_schematic_mutation", findings)
        self.assertIn("unsupported_label_api", findings)
        self.assertIn("approved_label_mutation_missing", findings)

    def test_transport_failure_after_start_is_a_setup_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            stdout = root / "stdout.jsonl"
            stderr = root / "stderr.log"
            stdout.write_text(
                '{"type":"thread.started","thread_id":"abc"}\n'
                '{"type":"turn.failed","error":{"message":"stream disconnected"}}\n',
                encoding="utf-8",
            )
            stderr.write_text(
                "failed to lookup address information\n", encoding="utf-8"
            )

            self.assertTrue(
                behavioral.session_setup_failure(
                    {"started": True, "stdout": str(stdout), "stderr": str(stderr)}
                )
            )

    def test_property_oracle_allows_only_the_requested_value_change(self) -> None:
        manifest = behavioral.load_manifest(MANIFEST)
        scenario = manifest["scenarios"][0]
        before = {
            "bom": {
                "R1": {"Reference": "R1", "Value": "10k", "Footprint": "R_0603"},
                "C1": {"Reference": "C1", "Value": "100n", "Footprint": "C_0603"},
            },
            "nets": {("R1", "1"): "/FILTER", ("C1", "1"): "/FILTER"},
        }
        after = {
            "bom": {
                "R1": {"Reference": "R1", "Value": "22k", "Footprint": "R_0603"},
                "C1": {"Reference": "C1", "Value": "100n", "Footprint": "C_0603"},
            },
            "nets": dict(before["nets"]),
        }

        self.assertEqual(behavioral.oracle_findings(scenario, before, after), [])
        after["nets"][("C1", "1")] = "/WRONG"
        self.assertIn(
            "net_membership_changed",
            behavioral.oracle_findings(scenario, before, after),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
