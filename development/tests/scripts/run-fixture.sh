#!/bin/zsh

set -euo pipefail

script_dir="$(cd "$(dirname "$0")" && pwd)"
repo_root="$(cd "$script_dir/../../.." && pwd)"
fixture_dir="$repo_root/development/tests/fixtures/rc-opamp-mcu"
kicad_cli="${KICAD_CLI:-/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli}"
work_dir="$(mktemp -d "${TMPDIR:-/tmp}/kicad-skill-fixture.XXXXXX")"

cleanup() {
  rm -rf "$work_dir"
}
trap cleanup EXIT

if [[ ! -x "$kicad_cli" ]]; then
  print -u2 "KiCad CLI not found: $kicad_cli"
  exit 2
fi

if [[ ! -f "$fixture_dir/rc_opamp_mcu_test.kicad_sch" ]]; then
  print -u2 "Fixture not found: $fixture_dir"
  exit 2
fi

project_dir="$work_dir/project"
output_dir="$work_dir/output"
cp -R "$fixture_dir" "$project_dir"
mkdir -p "$output_dir"

schematic="$project_dir/rc_opamp_mcu_test.kicad_sch"

"$kicad_cli" sch export bom \
  --output "$output_dir/rc_opamp_mcu_test.csv" \
  --fields 'Reference,Value,Footprint,${QUANTITY}' \
  --labels 'Reference,Value,Footprint,Qty' \
  "$schematic"

"$kicad_cli" sch export netlist \
  --format kicadsexpr \
  --output "$output_dir/rc_opamp_mcu_test.net" \
  "$schematic"

"$kicad_cli" sch export netlist \
  --format kicadxml \
  --output "$output_dir/rc_opamp_mcu_test.net.xml" \
  "$schematic"

"$kicad_cli" sch erc \
  --format json \
  --severity-all \
  --output "$output_dir/rc_opamp_mcu_test.erc.json" \
  "$schematic"

python3 "$script_dir/check_fixture.py" \
  --bom "$output_dir/rc_opamp_mcu_test.csv" \
  --netlist "$output_dir/rc_opamp_mcu_test.net" \
  --erc "$output_dir/rc_opamp_mcu_test.erc.json"
