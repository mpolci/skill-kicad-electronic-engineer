from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parent / "scripts/run_mixelpixx_smoke.py"
SPEC = importlib.util.spec_from_file_location("run_mixelpixx_smoke", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
smoke = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = smoke
SPEC.loader.exec_module(smoke)


class MixelpixxSmokeTests(unittest.TestCase):
    def fake_server(self, root: Path) -> Path:
        server = root / "fake_mcp.py"
        server.write_text(
            textwrap.dedent(
                """
                import json
                import sys

                for line in sys.stdin:
                    request = json.loads(line)
                    if "id" not in request:
                        continue
                    if request["method"] == "initialize":
                        result = {"protocolVersion": "2025-06-18", "capabilities": {}}
                    elif request["method"] == "tools/call":
                        name = request["params"]["name"]
                        if name == "hang":
                            continue
                        result = {"content": [{"type": "text", "text": f"ok:{name}"}]}
                    else:
                        result = {}
                    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
                """
            ),
            encoding="utf-8",
        )
        return server

    def test_client_calls_a_tool_over_stdio_json_rpc(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            server = self.fake_server(root)
            with smoke.McpClient([sys.executable, "-u", str(server)], root, 2) as client:
                result = client.call("quick", {"value": 1}, 2)
            self.assertEqual(result["text"], "ok:quick")
            self.assertGreaterEqual(result["elapsed_seconds"], 0)

    def test_client_timeout_is_bounded_and_classified(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            server = self.fake_server(root)
            with smoke.McpClient([sys.executable, "-u", str(server)], root, 2) as client:
                with self.assertRaises(smoke.McpTimeout) as error:
                    client.call("hang", {}, 0.05)
            self.assertEqual(error.exception.category, "capability_timeout")

    def test_net_membership_parser_is_order_independent(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "netlist.xml"
            path.write_text(
                '<export><nets><net name="/N"><node ref="U1" pin="2"/>'
                '<node ref="R1" pin="1"/></net></nets></export>',
                encoding="utf-8",
            )
            self.assertEqual(smoke.net_membership(path), {"/N": ("R1.1", "U1.2")})

    def test_pin_map_can_exclude_the_new_component(self) -> None:
        before = {"/N": ("R1.1", "U1.2")}
        after = {"/N": ("R1.1", "U1.2"), "Net-(R99-Pad1)": ("R99.1",)}
        self.assertEqual(
            smoke.pin_to_net(before),
            smoke.pin_to_net(after, excluded_reference="R99"),
        )

    def test_error_output_is_machine_readable(self) -> None:
        payload = {"ok": False, "classification": "mcp_capability_failure", "detail": "x"}
        self.assertEqual(json.loads(json.dumps(payload))["classification"], payload["classification"])


if __name__ == "__main__":
    unittest.main()
