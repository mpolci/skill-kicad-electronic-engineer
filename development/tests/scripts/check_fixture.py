#!/usr/bin/env python3
"""Check the KiCad CLI output for the rc-opamp-mcu development fixture."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path


EXPECTED_BOM = {"BT1", "C1", "C2", "R1", "U1", "U2"}
EXPECTED_NETS = {
    "/FILTER_IN": {("R1", "2"), ("U1", "7")},
    "/FILTER_NODE": {("C1", "1"), ("R1", "1"), ("U2", "1")},
    "/FILTERED_OUT": {("U2", "3"), ("U2", "4")},
    "/GND": {
        ("BT1", "2"),
        ("C1", "2"),
        ("C2", "2"),
        ("U1", "4"),
        ("U2", "2"),
    },
    "/VCC_3V3": {("BT1", "1"), ("C2", "1"), ("U1", "8"), ("U2", "5")},
}
EXPECTED_ERC = Counter({"pin_not_connected": 5, "endpoint_off_grid": 12})


def fail(message: str) -> None:
    print(f"FAIL: {message}", file=sys.stderr)
    raise SystemExit(1)


def load_bom(path: Path) -> set[str]:
    with path.open(newline="", encoding="utf-8") as file:
        return {row["Reference"] for row in csv.DictReader(file)}


def load_nets(path: Path) -> dict[str, set[tuple[str, str]]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    nets: dict[str, set[tuple[str, str]]] = {}

    index = 0
    while index < len(lines):
        if not re.fullmatch(r"\s*\(net\s*", lines[index]):
            index += 1
            continue

        depth = 0
        block: list[str] = []
        while index < len(lines):
            line = lines[index]
            block.append(line)
            depth += line.count("(") - line.count(")")
            index += 1
            if depth == 0:
                break

        text = "\n".join(block)
        name_match = re.search(r'\(name "([^"]+)"\)', text)
        if name_match is None:
            continue
        nodes = {
            (reference, pin)
            for reference, pin in re.findall(
                r'\(ref "([^"]+)"\).*?\(pin "([^"]+)"\)', text, re.DOTALL
            )
        }
        nets[name_match.group(1)] = nodes

    return nets


def load_erc_counts(path: Path) -> Counter[str]:
    report = json.loads(path.read_text(encoding="utf-8"))
    return Counter(
        violation["type"]
        for sheet in report.get("sheets", [])
        for violation in sheet.get("violations", [])
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bom", type=Path, required=True)
    parser.add_argument("--netlist", type=Path, required=True)
    parser.add_argument("--erc", type=Path, required=True)
    args = parser.parse_args()

    actual_bom = load_bom(args.bom)
    if actual_bom != EXPECTED_BOM:
        fail(f"unexpected BOM references: {sorted(actual_bom)}")

    actual_nets = load_nets(args.netlist)
    for net_name, expected_nodes in EXPECTED_NETS.items():
        actual_nodes = actual_nets.get(net_name)
        if actual_nodes != expected_nodes:
            fail(
                f"unexpected nodes on {net_name}: "
                f"expected {sorted(expected_nodes)}, got {sorted(actual_nodes or set())}"
            )

    actual_erc = load_erc_counts(args.erc)
    if actual_erc != EXPECTED_ERC:
        fail(f"unexpected ERC baseline: {dict(actual_erc)}")

    print("PASS: fixture BOM, critical nets, and KiCad 10.0.5 ERC baseline match.")


if __name__ == "__main__":
    main()
