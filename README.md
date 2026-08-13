# KiCad Electronics Engineer

> A Codex skill for engineering-aware KiCad schematic work.

`kicad-electronics-engineer` helps an AI agent design, analyse, review and modify KiCad electronics projects without treating a schematic as plain text. It combines engineering judgement with an API-first workflow, then uses KiCad CLI for independent, non-destructive verification.

The installable package is [`skill/`](skill/). Everything in [`development/`](development/) exists only to build and validate that package.

## What it covers

- Circuit analysis: power trees, interfaces, timing, protection, component ratings and constraints.
- Component and footprint recommendations grounded in electrical fit, implementation and lifecycle risk.
- KiCad schematic changes through the `kicad-mixelpixx` MCP server.
- Declarative, atomic local/global labels directly on schematic pins, from one
  operation to a larger batch, through a standalone KiCad 10 script.
- Verification of changed schematics through visual exports, netlists, BOMs and, when appropriate, PCB parity and DRC checks.
- PCB-oriented review: placement, return paths, decoupling, EMI/EMC, connector robustness and manufacturability.

The skill is intentionally conservative: it requires the schematic MCP for
`.kicad_sch` mutations except the deliberately narrow standalone direct-pin
net-label operation, and stops if the selected tool cannot safely complete its
operation. It does not directly edit `.kicad_pcb` files.

## Requirements

- A Codex environment with the `kicad-mixelpixx` MCP server configured globally.
- KiCad CLI for independent verification. The current development environment uses:

  ```text
  /Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
  ```
- Python 3.10 or newer for the standalone net-label tool; no third-party
  runtime Python dependencies are required.

## Use it

Invoke the installed skill explicitly when needed:

```text
Use $kicad-electronics-engineer to review the power tree in this KiCad project.
```

It is also designed to trigger for KiCad-related requests involving schematic design or review, component selection, connectivity, footprints, power and interface analysis, or PCB guidance tied to a KiCad project.

## Direct pin net labels

The installable skill includes `scripts/add_netlabels.py` for a small,
declarative operation: add or reconcile local/global labels by `reference + pin`
in one atomic batch, including a one-item batch. Its operational contract,
examples, limits, and required follow-up verification live in
[`skill/references/add-netlabels.md`](skill/references/add-netlabels.md).
Technical design and decisions live under
[`development/docs/`](development/docs/).

## Installation

Codex loads a skill directory that contains `SKILL.md` directly. In this repository, that directory is [`skill/`](skill/), not the repository root. See the [official OpenAI skill documentation](https://learn.chatgpt.com/docs/build-skills) for discovery scopes and distribution options.

For personal use, create a symlink in Codex's user skill directory after cloning this repository:

```bash
mkdir -p "$HOME/.agents/skills"
ln -s /absolute/path/to/kicad-electronics-engineer/skill \
  "$HOME/.agents/skills/kicad-electronics-engineer"
```

For a skill scoped to one target repository, link the same `skill/` directory into that repository instead:

```bash
mkdir -p /absolute/path/to/target-repository/.agents/skills
ln -s /absolute/path/to/kicad-electronics-engineer/skill \
  /absolute/path/to/target-repository/.agents/skills/kicad-electronics-engineer
```

Restart Codex if the skill does not appear immediately. To distribute it to other users, package `skill/` in a Codex plugin.

## Development

The installable content is isolated in [`skill/`](skill/):
[`skill/SKILL.md`](skill/SKILL.md), its `agents/` metadata, agent-facing
`references/`, and reusable `scripts/`. Fixtures, test plans and test scripts
stay in [`development/tests/`](development/tests/), so they are not part of the
loaded skill.

Validate the skill after every substantive update:

```bash
python3 /Users/marcopolci/.codex/skills/.system/skill-creator/scripts/quick_validate.py skill
```

Run the reproducible KiCad CLI baseline check with:

```bash
./development/tests/scripts/run-fixture.sh
```

Run the standalone tool's unit and KiCad CLI integration tests with:

```bash
python3 -m unittest discover -s development/tests -p 'test_*.py' -v
```

For MCP mutations, follow [`development/tests/TEST_PLAN.md`](development/tests/TEST_PLAN.md). Each run starts from a fresh copy of the fixture; verify visual output and a before/after netlist whenever connectivity needs proof.

## Repository layout

```text
.
├── skill/              # Installable skill package
│   ├── SKILL.md        # Agent instructions and trigger metadata
│   ├── agents/         # Codex UI metadata
│   ├── references/     # Agent-facing operational documentation
│   └── scripts/        # Reusable runtime tools
├── development/
│   ├── docs/           # Technical design and decision records
│   │   └── decisions/  # Architecture decision records
│   └── tests/          # Fixtures, oracles, and verification
├── README.md           # Project front page
└── .gitignore
```

## Scope

This repository contains the skill itself, not a KiCad reference design. Hardware recommendations remain subject to the project requirements, datasheets, board layout review and physical validation.
