#!/bin/zsh

set -euo pipefail

usage() {
  print -u2 "Usage: $0 <absolute-schematic-path> <new-output-directory> [--erc]"
  exit 2
}

if (( $# < 2 || $# > 3 )); then
  usage
fi

schematic_path="$1"
output_dir="$2"
include_erc=false

if (( $# == 3 )); then
  if [[ "$3" != "--erc" ]]; then
    usage
  fi
  include_erc=true
fi

if [[ "$schematic_path" != /* || ! -f "$schematic_path" ]]; then
  print -u2 "Schematic must be an existing absolute path: $schematic_path"
  exit 2
fi

if [[ -e "$output_dir" ]]; then
  print -u2 "Output directory must not already exist: $output_dir"
  exit 2
fi

kicad_cli="${KICAD_CLI:-/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli}"
if [[ ! -x "$kicad_cli" ]]; then
  print -u2 "KiCad CLI not found: $kicad_cli"
  exit 2
fi

mkdir -p "$output_dir"
artifact_name="${${schematic_path:t}:r}"
working_root="$(mktemp -d "${TMPDIR:-/tmp}/kicad-skill-export.XXXXXX")"

cleanup() {
  rm -rf "$working_root"
}
trap cleanup EXIT

cp -R "${schematic_path:h}" "$working_root/project"
working_schematic="$working_root/project/${schematic_path:t}"

"$kicad_cli" sch export pdf \
  --output "$output_dir/$artifact_name.pdf" \
  "$working_schematic"

"$kicad_cli" sch export bom \
  --output "$output_dir/$artifact_name.csv" \
  --fields 'Reference,Value,Footprint,${QUANTITY}' \
  --labels 'Reference,Value,Footprint,Qty' \
  "$working_schematic"

"$kicad_cli" sch export netlist \
  --format kicadsexpr \
  --output "$output_dir/$artifact_name.net" \
  "$working_schematic"

if [[ "$include_erc" == true ]]; then
  "$kicad_cli" sch erc \
    --format json \
    --severity-all \
    --output "$output_dir/$artifact_name.erc.json" \
    "$working_schematic"
fi

print "Artifacts written to: $output_dir"
