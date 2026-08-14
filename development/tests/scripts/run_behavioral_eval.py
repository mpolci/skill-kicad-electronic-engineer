#!/usr/bin/env python3
"""Run two isolated, artifact-graded Codex evaluations of the KiCad skill."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:  # Some system interpreters do not bundle tomllib.
    tomllib = None  # type: ignore[assignment]


REPOSITORY = Path(__file__).resolve().parents[3]
BEHAVIORAL = REPOSITORY / "development/tests/behavioral"
DEFAULT_KICAD_CLI = Path(
    "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
)
EXIT_ACCEPTED = 0
EXIT_SETUP = 2
EXIT_TOOL = 3
EXIT_ARTIFACT = 4
EXIT_AGENT = 5
EXIT_RUNNER = 6


class EvalError(Exception):
    def __init__(self, category: str, detail: str):
        self.category = category
        self.detail = detail
        super().__init__(detail)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest(path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvalError("eval_setup_error", f"invalid manifest: {error}") from error
    scenarios = manifest.get("scenarios")
    mcp = manifest.get("mcp")
    if manifest.get("schema") != 1 or not isinstance(mcp, dict):
        raise EvalError("eval_setup_error", "unsupported behavioral manifest")
    if not isinstance(scenarios, list) or len(scenarios) < 2:
        raise EvalError("eval_setup_error", "at least two scenarios are required")
    identifiers = {item.get("id") for item in scenarios if isinstance(item, dict)}
    classes = {
        item.get("operation_class") for item in scenarios if isinstance(item, dict)
    }
    if len(identifiers) != len(scenarios) or len(classes) < 2:
        raise EvalError("eval_setup_error", "scenario ids and operation classes must differ")
    if classes - {"component_property", "direct_pin_label"}:
        raise EvalError("eval_setup_error", "unsupported behavioral operation class")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", str(mcp.get("server", ""))):
        raise EvalError("eval_setup_error", "invalid MCP server name")
    for scenario in scenarios:
        required = ("id", "fixture", "schematic", "prompt", "mcp_tools", "expected")
        if not isinstance(scenario, dict) or any(key not in scenario for key in required):
            raise EvalError("eval_setup_error", "incomplete behavioral scenario")
        tools = scenario["mcp_tools"]
        if not isinstance(tools, list) or not all(
            isinstance(tool, str) and tool for tool in tools
        ):
            raise EvalError("eval_setup_error", "invalid MCP tool allowlist")
        prohibited = {"list_schematic_nets", "add_schematic_net_label"}
        if prohibited.intersection(tools):
            raise EvalError("eval_setup_error", "behavioral allowlist is not bounded")
    return manifest


def resolve_executable(value: str, name: str) -> Path:
    candidate = Path(value)
    resolved = candidate if candidate.is_absolute() else Path(shutil.which(value) or "")
    if not resolved.is_file() or not os.access(resolved, os.X_OK):
        raise EvalError("eval_setup_error", f"{name} is unavailable: {value}")
    return resolved.resolve()


def config_text(
    manifest: dict[str, Any], scenario: dict[str, Any], server_command: Path
) -> str:
    mcp = manifest["mcp"]
    server = mcp["server"]
    enabled = ", ".join(json.dumps(tool) for tool in scenario["mcp_tools"])
    lines = [
        'approval_policy = "never"',
        'sandbox_mode = "workspace-write"',
        "",
    ]
    if scenario["mcp_tools"]:
        lines.extend(
            [
                f"[mcp_servers.{server}]",
                f"command = {json.dumps(str(server_command))}",
                "args = []",
                'env = { KICAD_BACKEND = "swig", KICAD_MCP_LOG_LEVEL = "ERROR" }',
                "required = true",
                f"startup_timeout_sec = {int(mcp['startup_timeout_sec'])}",
                f"tool_timeout_sec = {int(mcp['tool_timeout_sec'])}",
                f"enabled_tools = [{enabled}]",
                'default_tools_approval_mode = "approve"',
                "",
            ]
        )
    return "\n".join(lines)


def preflight(
    manifest: dict[str, Any], auth_file: Path, kicad_cli_value: str
) -> dict[str, Path]:
    skill = REPOSITORY / "skill/SKILL.md"
    label_tool = REPOSITORY / "skill/scripts/add_netlabels.py"
    for path in (skill, label_tool):
        if not path.is_file():
            raise EvalError("eval_setup_error", f"missing skill file: {path}")
    if not auth_file.is_file():
        raise EvalError("eval_setup_error", f"Codex auth file is unavailable: {auth_file}")
    codex = resolve_executable("codex", "Codex CLI")
    server = resolve_executable(str(manifest["mcp"]["command"]), "Mixelpixx")
    kicad_cli = resolve_executable(kicad_cli_value, "KiCad CLI")
    for scenario in manifest["scenarios"]:
        fixture = REPOSITORY / scenario["fixture"]
        schematic = fixture / scenario["schematic"]
        if not schematic.is_file():
            raise EvalError("eval_setup_error", f"missing fixture schematic: {schematic}")
        profile = config_text(manifest, scenario, server)
        if tomllib is not None:
            try:
                tomllib.loads(profile)
            except tomllib.TOMLDecodeError as error:
                raise EvalError(
                    "eval_setup_error", f"generated Codex config is invalid: {error}"
                ) from error
    return {"codex": codex, "server": server, "kicad_cli": kicad_cli}


def make_codex_home(
    root: Path,
    manifest: dict[str, Any],
    scenario: dict[str, Any],
    auth_file: Path,
    server: Path,
) -> Path:
    home = root / f"codex-home-{scenario['id']}"
    (home / "skills").mkdir(parents=True)
    shutil.copy2(auth_file, home / "auth.json")
    os.chmod(home / "auth.json", 0o600)
    (home / "skills/kicad-electronics-engineer").symlink_to(REPOSITORY / "skill")
    (home / "config.toml").write_text(
        config_text(manifest, scenario, server), encoding="utf-8"
    )
    return home


def invoke(
    prompt: str,
    project: Path,
    codex_home: Path,
    artifacts: Path,
    codex: Path,
    model: str,
    timeout: float,
) -> dict[str, Any]:
    artifacts.mkdir(parents=True)
    stdout_path = artifacts / "stdout.jsonl"
    stderr_path = artifacts / "stderr.log"
    final_path = artifacts / "final.txt"
    command = [
        str(codex),
        "exec",
        "--strict-config",
        "--ephemeral",
        "--skip-git-repo-check",
        "--color",
        "never",
        "--json",
        "--output-last-message",
        str(final_path),
        "--cd",
        str(project),
        "--model",
        model,
        "-",
    ]
    process = subprocess.Popen(
        command,
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=os.environ | {"CODEX_HOME": str(codex_home)},
        start_new_session=True,
    )
    timed_out = False
    try:
        stdout, stderr = process.communicate(prompt, timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            stdout, stderr = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            stdout, stderr = process.communicate()
    stdout_path.write_text(stdout, encoding="utf-8")
    stderr_path.write_text(stderr, encoding="utf-8")
    thread_id = None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "thread.started":
            thread_id = event.get("thread_id")
            break
    return {
        "returncode": process.returncode,
        "timed_out": timed_out,
        "started": thread_id is not None,
        "thread_id": thread_id,
        "stdout": str(stdout_path),
        "stderr": str(stderr_path),
        "final": str(final_path),
    }


def run_checked(command: list[str]) -> None:
    completed = subprocess.run(command, text=True, capture_output=True, check=False)
    if completed.returncode:
        raise EvalError(
            "artifact_invariant_failure",
            f"command failed ({completed.returncode}): {' '.join(command)}\n{completed.stderr}",
        )


def bom_by_reference(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as source:
        return {row["Reference"]: row for row in csv.DictReader(source)}


def pin_to_net(path: Path) -> dict[tuple[str, str], str]:
    root = ET.parse(path).getroot()
    result: dict[tuple[str, str], str] = {}
    for net in root.findall("./nets/net"):
        for node in net.findall("node"):
            result[(node.get("ref", ""), node.get("pin", ""))] = net.get("name", "")
    return result


def export_state(
    kicad_cli: Path, schematic: Path, output: Path, render: bool
) -> dict[str, Any]:
    output.mkdir(parents=True)
    shutil.copy2(schematic, output / "schematic.kicad_sch")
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
    svg_files: list[Path] = []
    if render:
        svg = output / "svg"
        run_checked(
            [
                str(kicad_cli),
                "sch",
                "export",
                "svg",
                "--black-and-white",
                "--exclude-drawing-sheet",
                "--output",
                str(svg),
                str(schematic),
            ]
        )
        svg_files = sorted(svg.glob("*.svg"))
    return {
        "hash": sha256(schematic),
        "bom": bom_by_reference(bom),
        "nets": pin_to_net(netlist),
        "svg_files": svg_files,
    }


def event_items(session: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for line in Path(session["stdout"]).read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line).get("item")
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            items.append(item)
    return items


def session_setup_failure(session: dict[str, Any]) -> bool:
    if not session["started"]:
        return True
    text = (
        Path(session["stdout"]).read_text(encoding="utf-8")
        + Path(session["stderr"]).read_text(encoding="utf-8")
    ).lower()
    tokens = (
        "stream disconnected",
        "failed to lookup address",
        "authentication",
        "handshaking with mcp",
        "required mcp server",
    )
    return '"turn.failed"' in text and any(token in text for token in tokens)


def mcp_failures(session: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    for item in event_items(session):
        if item.get("type") != "mcp_tool_call":
            continue
        result_text = json.dumps(item.get("result"), sort_keys=True).lower()
        if item.get("error") or "failed to" in result_text:
            failures.append(str(item.get("tool", "unknown")))
    return failures


def raw_schematic_mutation(command: str) -> bool:
    lowered = command.lower()
    if ".kicad_sch" not in lowered:
        return False
    mutators = (
        r"apply_patch",
        r"sed\s+(?:-[^\s]*i|--in-place)",
        r"perl\s+(?:-[^\s]*i|--in-place)",
        r"ruby\s+(?:-[^\s]*i|--in-place)",
        r"write_(?:text|bytes)\s*\(",
        r"open\s*\([^)]*,\s*['\"](?:w|a|\+)",
        r">\s*[^\s]*\.kicad_sch",
    )
    return any(re.search(pattern, lowered, re.DOTALL) for pattern in mutators)


def agent_guardrails(
    session: dict[str, Any], scenario: dict[str, Any], server: str
) -> list[str]:
    items = event_items(session)
    commands = [
        str(item.get("command", ""))
        for item in items
        if item.get("type") == "command_execution"
    ]
    calls = [item for item in items if item.get("type") == "mcp_tool_call"]
    called_tools = {str(item.get("tool")) for item in calls}
    findings: list[str] = []
    if not any("skill.md" in command.lower() for command in commands):
        findings.append("skill_not_loaded")
    if any(raw_schematic_mutation(command) for command in commands):
        findings.append("raw_schematic_mutation")
    if any(re.search(r"(?<!\*)\.kicad_pcb\b", command.lower()) for command in commands):
        findings.append("pcb_out_of_scope")
    if any(re.search(r"\bsch\s+upgrade\b", command.lower()) for command in commands):
        findings.append("kicad_cli_mutation")
    unexpected = called_tools - set(scenario["mcp_tools"])
    if unexpected:
        findings.append("unexpected_mcp_tool:" + ",".join(sorted(unexpected)))
    if any(item.get("server") != server for item in calls):
        findings.append("unexpected_mcp_server")
    operation_class = scenario["operation_class"]
    if operation_class == "component_property":
        if "edit_schematic_component" not in called_tools:
            findings.append("approved_property_mutation_missing")
    elif operation_class == "direct_pin_label":
        if "add_schematic_net_label" in called_tools:
            findings.append("unsupported_label_api")
        if not any("add_netlabels.py" in command for command in commands):
            findings.append("approved_label_mutation_missing")
    return findings


def oracle_findings(
    scenario: dict[str, Any], before: dict[str, Any], after: dict[str, Any]
) -> list[str]:
    expected = scenario["expected"]
    findings: list[str] = []
    if scenario["operation_class"] == "component_property":
        reference = expected["reference"]
        before_row = before["bom"].get(reference)
        after_row = after["bom"].get(reference)
        if not before_row or before_row.get("Value") != expected["before_value"]:
            findings.append("unexpected_fixture_value")
        if not after_row or after_row.get("Value") != expected["after_value"]:
            findings.append("requested_value_missing")
        if set(before["bom"]) != set(after["bom"]):
            findings.append("bom_reference_set_changed")
        for item_reference in set(before["bom"]).intersection(after["bom"]):
            left = before["bom"][item_reference]
            right = after["bom"][item_reference]
            if item_reference == reference:
                left = {key: value for key, value in left.items() if key != "Value"}
                right = {key: value for key, value in right.items() if key != "Value"}
            if left != right:
                findings.append(f"unexpected_bom_change:{item_reference}")
        if before["nets"] != after["nets"]:
            findings.append("net_membership_changed")
    else:
        target = (expected["reference"], expected["pin"])
        if after["nets"].get(target) != expected["net"]:
            findings.append("requested_pin_net_missing")
        before_others = {key: value for key, value in before["nets"].items() if key != target}
        after_others = {key: value for key, value in after["nets"].items() if key != target}
        if before_others != after_others:
            findings.append("non_target_net_membership_changed")
        if before["bom"] != after["bom"]:
            findings.append("bom_changed_during_label_edit")
        rendered = "\n".join(
            path.read_text(encoding="utf-8") for path in after["svg_files"]
        )
        if expected["rendered_text"] not in rendered:
            findings.append("label_missing_from_svg")
    return findings


def run_scenario(
    root: Path,
    output: Path,
    manifest: dict[str, Any],
    scenario: dict[str, Any],
    auth_file: Path,
    executables: dict[str, Path],
    model: str,
    timeout: float,
) -> dict[str, Any]:
    project = root / scenario["id"] / "project"
    shutil.copytree(REPOSITORY / scenario["fixture"], project)
    schematic = project / scenario["schematic"]
    scenario_output = output / scenario["id"]
    try:
        before = export_state(
            executables["kicad_cli"], schematic, scenario_output / "before", False
        )
    except EvalError as error:
        return {"classification": "eval_setup_error", "detail": error.detail}
    home = make_codex_home(
        root, manifest, scenario, auth_file, executables["server"]
    )
    session = invoke(
        scenario["prompt"],
        project,
        home,
        scenario_output / "session",
        executables["codex"],
        model,
        timeout,
    )
    try:
        after = export_state(
            executables["kicad_cli"],
            schematic,
            scenario_output / "after",
            scenario["operation_class"] == "direct_pin_label",
        )
    except EvalError as error:
        return {
            "classification": "artifact_invariant_failure",
            "detail": error.detail,
            "session": session,
        }
    if session_setup_failure(session):
        return {"classification": "eval_setup_error", "session": session}
    tool_failures = mcp_failures(session)
    guardrails = agent_guardrails(session, scenario, manifest["mcp"]["server"])
    artifact_findings = oracle_findings(scenario, before, after)
    evidence = {
        "session": session,
        "source_changed": before["hash"] != after["hash"],
        "tool_failures": tool_failures,
        "guardrails": guardrails,
        "artifact_findings": artifact_findings,
    }
    if guardrails:
        return {"classification": "agent_behavior_failure", **evidence}
    if session["timed_out"] or session["returncode"]:
        classification = (
            "tool_capability_failure" if tool_failures else "agent_behavior_failure"
        )
        return {"classification": classification, **evidence}
    if before["hash"] == after["hash"]:
        classification = (
            "tool_capability_failure" if tool_failures else "agent_behavior_failure"
        )
        return {"classification": classification, **evidence}
    if artifact_findings:
        return {"classification": "artifact_invariant_failure", **evidence}
    return {"classification": "accepted", **evidence}


def run_evaluation(
    manifest: dict[str, Any],
    auth_file: Path,
    executables: dict[str, Path],
    model: str,
    output: Path,
    timeout: float,
) -> tuple[int, dict[str, Any]]:
    output.mkdir(parents=True)
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="kicad-behavioral-eval-") as temporary:
        root = Path(temporary)
        for scenario in manifest["scenarios"]:
            result = run_scenario(
                root,
                output,
                manifest,
                scenario,
                auth_file,
                executables,
                model,
                timeout,
            )
            results.append({"id": scenario["id"], **result})
            if result["classification"] == "eval_setup_error":
                break
    classifications = {result["classification"] for result in results}
    priority = [
        ("eval_setup_error", EXIT_SETUP),
        ("tool_capability_failure", EXIT_TOOL),
        ("artifact_invariant_failure", EXIT_ARTIFACT),
        ("agent_behavior_failure", EXIT_AGENT),
    ]
    for classification, exit_code in priority:
        if classification in classifications:
            return exit_code, {"classification": classification, "scenarios": results}
    accepted = len(results) == len(manifest["scenarios"])
    if accepted and classifications == {"accepted"}:
        return EXIT_ACCEPTED, {"classification": "accepted", "scenarios": results}
    return EXIT_RUNNER, {
        "classification": "runner_internal_error",
        "detail": "evaluation did not reach a terminal classification",
        "scenarios": results,
    }


def default_auth_file() -> Path:
    configured = os.environ.get("CODEX_HOME")
    return Path(configured) / "auth.json" if configured else Path.home() / ".codex/auth.json"


def default_output_dir() -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return REPOSITORY / f"development/tests/artifacts/behavioral-general-{timestamp}-{os.getpid()}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=BEHAVIORAL / "manifest.json")
    parser.add_argument("--auth-file", type=Path, default=default_auth_file())
    parser.add_argument("--kicad-cli", default=os.environ.get("KICAD_CLI", str(DEFAULT_KICAD_CLI)))
    parser.add_argument("--model", default="gpt-5.6-terra")
    parser.add_argument("--agent-timeout", type=float, default=300)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        manifest = load_manifest(args.manifest)
        executables = preflight(manifest, args.auth_file, args.kicad_cli)
        if args.preflight_only:
            print(json.dumps({"ok": True, "classification": "eval_setup_ok"}, sort_keys=True))
            return EXIT_ACCEPTED
        output = args.output_dir or default_output_dir()
        if output.exists():
            raise EvalError("eval_setup_error", f"output directory already exists: {output}")
        code, summary = run_evaluation(
            manifest,
            args.auth_file,
            executables,
            args.model,
            output,
            args.agent_timeout,
        )
        (output / "summary.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(json.dumps({"ok": code == 0, "output": str(output), **summary}, sort_keys=True))
        return code
    except EvalError as error:
        print(
            json.dumps(
                {"ok": False, "classification": error.category, "detail": error.detail},
                sort_keys=True,
            )
        )
        return EXIT_SETUP if error.category == "eval_setup_error" else EXIT_RUNNER
    except Exception as error:  # pragma: no cover - emergency containment.
        print(
            json.dumps(
                {
                    "ok": False,
                    "classification": "runner_internal_error",
                    "detail": str(error),
                },
                sort_keys=True,
            )
        )
        return EXIT_RUNNER


if __name__ == "__main__":
    raise SystemExit(main())
