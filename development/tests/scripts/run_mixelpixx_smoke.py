#!/usr/bin/env python3
"""Run bounded, direct Mixelpixx schematic capability smoke tests."""

from __future__ import annotations

import argparse
import csv
import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from collections import deque
from pathlib import Path
from typing import Any


REPOSITORY = Path(__file__).resolve().parents[3]
FIXTURE = REPOSITORY / "development/tests/fixtures/rc-opamp-mcu"
SCHEMATIC_NAME = "rc_opamp_mcu_test.kicad_sch"
EXIT_SETUP = 2
EXIT_CAPABILITY = 3
EXIT_INVARIANT = 4
EXIT_RUNNER = 5


class SmokeError(Exception):
    def __init__(self, category: str, detail: str):
        self.category = category
        self.detail = detail
        super().__init__(detail)


class McpTimeout(SmokeError):
    def __init__(self, detail: str):
        super().__init__("capability_timeout", detail)


class McpClient:
    def __init__(self, command: list[str], cwd: Path, startup_timeout: float):
        environment = os.environ | {
            "KICAD_BACKEND": "swig",
            "KICAD_MCP_LOG_LEVEL": "ERROR",
        }
        self.process = subprocess.Popen(
            command,
            cwd=cwd,
            env=environment,
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=1,
        )
        self.messages: queue.Queue[dict[str, Any]] = queue.Queue()
        self.stderr_tail: deque[str] = deque(maxlen=80)
        self.next_id = 1
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()
        self.request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "kicad-skill-smoke", "version": "1"},
            },
            startup_timeout,
        )
        self.notify("notifications/initialized", {})

    def _read_stdout(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(message, dict):
                self.messages.put(message)

    def _read_stderr(self) -> None:
        assert self.process.stderr is not None
        for line in self.process.stderr:
            self.stderr_tail.append(line.rstrip())

    def _send(self, payload: dict[str, Any]) -> None:
        if self.process.poll() is not None:
            raise SmokeError(
                "mcp_process_failed",
                f"Mixelpixx exited with {self.process.returncode}: {self.stderr_text()}",
            )
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
        self.process.stdin.flush()

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        request_id = self.next_id
        self.next_id += 1
        self._send(
            {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        )
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise McpTimeout(f"{method} exceeded {timeout:.1f}s")
            try:
                response = self.messages.get(timeout=min(remaining, 0.25))
            except queue.Empty:
                if self.process.poll() is not None:
                    raise SmokeError(
                        "mcp_process_failed",
                        f"Mixelpixx exited with {self.process.returncode}: {self.stderr_text()}",
                    )
                continue
            if response.get("id") != request_id:
                continue
            if "error" in response:
                raise SmokeError("mcp_protocol_error", json.dumps(response["error"]))
            result = response.get("result")
            if not isinstance(result, dict):
                raise SmokeError("mcp_protocol_error", "response result is not an object")
            return result

    def call(self, name: str, arguments: dict[str, Any], timeout: float) -> dict[str, Any]:
        started = time.monotonic()
        result = self.request(
            "tools/call", {"name": name, "arguments": arguments}, timeout
        )
        elapsed = time.monotonic() - started
        content = result.get("content", [])
        text = "\n".join(
            item.get("text", "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        )
        if result.get("isError") or text.startswith("Failed to"):
            raise SmokeError("mcp_capability_failure", f"{name}: {text}")
        return {"name": name, "elapsed_seconds": round(elapsed, 3), "text": text}

    def stderr_text(self) -> str:
        return "\n".join(self.stderr_tail)

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            if stream is not None:
                stream.close()

    def __enter__(self) -> "McpClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def run_checked(command: list[str]) -> None:
    completed = subprocess.run(command, text=True, capture_output=True, check=False)
    if completed.returncode:
        raise SmokeError(
            "artifact_export_failure",
            f"command failed ({completed.returncode}): {' '.join(command)}\n{completed.stderr}",
        )


def export_artifacts(kicad_cli: Path, schematic: Path, output: Path) -> tuple[Path, Path]:
    output.mkdir(parents=True)
    bom = output / "bom.csv"
    netlist = output / "netlist.xml"
    run_checked(
        [
            str(kicad_cli),
            "sch",
            "export",
            "bom",
            "--output",
            str(bom),
            "--fields",
            "Reference,Value,Footprint,${QUANTITY}",
            "--labels",
            "Reference,Value,Footprint,Qty",
            str(schematic),
        ]
    )
    run_checked(
        [
            str(kicad_cli),
            "sch",
            "export",
            "netlist",
            "--format",
            "kicadxml",
            "--output",
            str(netlist),
            str(schematic),
        ]
    )
    return bom, netlist


def bom_by_reference(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as source:
        return {row["Reference"]: row for row in csv.DictReader(source)}


def net_membership(path: Path) -> dict[str, tuple[str, ...]]:
    root = ET.parse(path).getroot()
    return {
        net.get("name", ""): tuple(
            sorted(f"{node.get('ref')}.{node.get('pin')}" for node in net.findall("node"))
        )
        for net in root.findall("./nets/net")
    }


def pin_to_net(
    membership: dict[str, tuple[str, ...]], excluded_reference: str | None = None
) -> dict[str, str]:
    result: dict[str, str] = {}
    for net, pins in membership.items():
        for pin in pins:
            reference, _, _ = pin.partition(".")
            if reference == excluded_reference:
                continue
            result[pin] = net
    return result


def require(condition: bool, detail: str) -> None:
    if not condition:
        raise SmokeError("artifact_invariant_failure", detail)


def preflight(server: Path, kicad_cli: Path) -> None:
    for path, name in ((server, "Mixelpixx"), (kicad_cli, "KiCad CLI")):
        if not path.is_file() or not os.access(path, os.X_OK):
            raise SmokeError("eval_setup_error", f"{name} is unavailable: {path}")
    if not (FIXTURE / SCHEMATIC_NAME).is_file():
        raise SmokeError("eval_setup_error", f"fixture is unavailable: {FIXTURE}")


def run_smoke(
    server: Path,
    kicad_cli: Path,
    startup_timeout: float,
    call_timeout: float,
    broad_timeout: float,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="kicad-mixelpixx-smoke-") as temporary:
        root = Path(temporary)
        property_project = root / "property-project"
        insertion_project = root / "insertion-project"
        pristine_project = root / "pristine-project"
        shutil.copytree(FIXTURE, property_project)
        shutil.copytree(FIXTURE, insertion_project)
        shutil.copytree(FIXTURE, pristine_project)
        property_schematic = property_project / SCHEMATIC_NAME
        insertion_schematic = insertion_project / SCHEMATIC_NAME
        pristine_schematic = pristine_project / SCHEMATIC_NAME

        property_before = export_artifacts(
            kicad_cli, property_schematic, root / "property-before"
        )
        insertion_before = export_artifacts(
            kicad_cli, insertion_schematic, root / "insertion-before"
        )
        operations: list[dict[str, Any]] = []
        broad_probe: dict[str, Any]

        with McpClient([str(server)], root, startup_timeout) as client:
            listed = client.call(
                "list_schematic_components",
                {
                    "schematicPath": str(property_schematic),
                    "filter": {"referencePrefix": "R"},
                },
                call_timeout,
            )
            require("R1:" in listed["text"], "component listing did not include R1")
            operations.append({k: v for k, v in listed.items() if k != "text"})

            pins = client.call(
                "get_schematic_pin_locations",
                {"schematicPath": str(property_schematic), "reference": "R1"},
                call_timeout,
            )
            require("Pin 1" in pins["text"] and "Pin 2" in pins["text"], "R1 pins missing")
            operations.append({k: v for k, v in pins.items() if k != "text"})

            before_component = client.call(
                "get_schematic_component",
                {"schematicPath": str(property_schematic), "reference": "R1"},
                call_timeout,
            )
            require('Value: "10k"' in before_component["text"], "unexpected initial R1 value")
            operations.append({k: v for k, v in before_component.items() if k != "text"})

            edited = client.call(
                "edit_schematic_component",
                {
                    "schematicPath": str(property_schematic),
                    "reference": "R1",
                    "value": "22k",
                },
                call_timeout,
            )
            operations.append({k: v for k, v in edited.items() if k != "text"})

            after_component = client.call(
                "get_schematic_component",
                {"schematicPath": str(property_schematic), "reference": "R1"},
                call_timeout,
            )
            require('Value: "22k"' in after_component["text"], "R1 edit was not re-read")
            operations.append({k: v for k, v in after_component.items() if k != "text"})

            added = client.call(
                "add_schematic_component",
                {
                    "schematicPath": str(insertion_schematic),
                    "symbol": "Device:R",
                    "reference": "R99",
                    "value": "1k",
                    "footprint": "Resistor_SMD:R_0603_1608Metric",
                    "position": {"x": 150, "y": 100},
                },
                call_timeout,
            )
            operations.append({k: v for k, v in added.items() if k != "text"})

            inserted = client.call(
                "get_schematic_component",
                {"schematicPath": str(insertion_schematic), "reference": "R99"},
                call_timeout,
            )
            require('Value: "1k"' in inserted["text"], "R99 insertion was not re-read")
            require(
                'Footprint: "Resistor_SMD:R_0603_1608Metric"' in inserted["text"],
                "R99 footprint was not represented",
            )
            operations.append({k: v for k, v in inserted.items() if k != "text"})

            inserted_pins = client.call(
                "get_schematic_pin_locations",
                {"schematicPath": str(insertion_schematic), "reference": "R99"},
                call_timeout,
            )
            require(
                "Pin 1" in inserted_pins["text"] and "Pin 2" in inserted_pins["text"],
                "R99 instantiated pin set is incomplete",
            )
            operations.append({k: v for k, v in inserted_pins.items() if k != "text"})

            try:
                probe = client.call(
                    "list_schematic_nets",
                    {"schematicPath": str(pristine_schematic)},
                    broad_timeout,
                )
                broad_probe = {
                    "classification": "responsive",
                    "elapsed_seconds": probe["elapsed_seconds"],
                }
            except McpTimeout:
                broad_probe = {
                    "classification": "timeout",
                    "timeout_seconds": broad_timeout,
                }
            except SmokeError as error:
                broad_probe = {
                    "classification": "error",
                    "detail": error.detail,
                }

        property_after = export_artifacts(
            kicad_cli, property_schematic, root / "property-after"
        )
        insertion_after = export_artifacts(
            kicad_cli, insertion_schematic, root / "insertion-after"
        )

        before_property_bom = bom_by_reference(property_before[0])
        after_property_bom = bom_by_reference(property_after[0])
        require(after_property_bom["R1"]["Value"] == "22k", "KiCad BOM missed R1 edit")
        require(
            net_membership(property_before[1]) == net_membership(property_after[1]),
            "property-only edit changed net membership",
        )
        require(
            set(before_property_bom) == set(after_property_bom),
            "property-only edit changed BOM references",
        )

        before_insertion_bom = bom_by_reference(insertion_before[0])
        after_insertion_bom = bom_by_reference(insertion_after[0])
        require("R99" not in before_insertion_bom, "R99 already exists in fixture")
        require(after_insertion_bom["R99"]["Value"] == "1k", "KiCad BOM missed R99")
        require(
            set(after_insertion_bom) == set(before_insertion_bom) | {"R99"},
            "component insertion changed unexpected BOM references",
        )
        before_insertion_nets = net_membership(insertion_before[1])
        after_insertion_nets = net_membership(insertion_after[1])
        require(
            pin_to_net(before_insertion_nets)
            == pin_to_net(after_insertion_nets, excluded_reference="R99"),
            "unconnected component insertion changed an existing pin's net membership",
        )

        return {
            "classification": "accepted",
            "required_capabilities": operations,
            "broad_net_probe": broad_probe,
            "invariants": {
                "property_edit_bom": "accepted",
                "property_edit_nets": "unchanged",
                "component_insertion_bom": "accepted",
                "component_insertion_existing_nets": "unchanged",
            },
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", type=Path)
    parser.add_argument(
        "--kicad-cli",
        type=Path,
        default=Path(
            os.environ.get(
                "KICAD_CLI", "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
            )
        ),
    )
    parser.add_argument("--startup-timeout", type=float, default=120)
    parser.add_argument("--call-timeout", type=float, default=30)
    parser.add_argument("--broad-timeout", type=float, default=10)
    parser.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args(argv)
    server = args.server or (
        Path(found) if (found := shutil.which("kicad-mcp-mixelpixx")) else Path("")
    )
    try:
        preflight(server, args.kicad_cli)
        if args.preflight_only:
            print(json.dumps({"ok": True, "classification": "eval_setup_ok"}, sort_keys=True))
            return 0
        summary = run_smoke(
            server,
            args.kicad_cli,
            args.startup_timeout,
            args.call_timeout,
            args.broad_timeout,
        )
        print(json.dumps({"ok": True, **summary}, sort_keys=True))
        return 0
    except SmokeError as error:
        print(
            json.dumps(
                {"ok": False, "classification": error.category, "detail": error.detail},
                sort_keys=True,
            )
        )
        if error.category == "eval_setup_error":
            return EXIT_SETUP
        if error.category in {
            "capability_timeout",
            "mcp_capability_failure",
            "mcp_process_failed",
            "mcp_protocol_error",
        }:
            return EXIT_CAPABILITY
        return EXIT_INVARIANT
    except Exception as error:  # pragma: no cover - emergency containment.
        print(
            json.dumps(
                {"ok": False, "classification": "runner_internal_error", "detail": str(error)},
                sort_keys=True,
            )
        )
        return EXIT_RUNNER


if __name__ == "__main__":
    raise SystemExit(main())
