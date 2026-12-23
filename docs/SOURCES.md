# Project sources

Where Bomders gets project data. Ordering for all of these is handled from this repo.
Paths are on the Windows PC. On another PC, use clones of `andersbandt/KiCAD` and `andersbandt/obsidian-pathless` (GitHub). Treat the KiCad and Obsidian files as read-only from a Bomders session.

## KiCad projects

Workspace: `C:/Users/ander/Documents/KiCAD/` (git repo, read its `CLAUDE.md` first). Projects are under `Projects/`.

| Project | Top schematic (under `Projects/`) | BOM file | Status (2026-12-22) |
|---|---|---|---|
| ATE mainboard v2 | `ate/ate_mainboard/ate_mainboard.kicad_sch` | `ate/ate_mainboard/fab/ate_mainboard_v2_bom.csv` (no MPN column) | Routed, user reviewing. Git branch `ate-mainboard-v2` |
| Hydroponics controller V2 | `hydroponics/hydroponics_controller/hydroponics_controller.kicad_sch` | `hydroponics/hydroponics_controller/hydroponics_controller_bom.csv` (has MPNs) | Routed, not ordered. Not in git yet, so only on the Windows PC |
| WWD | `WWD/WWD/WWD.kicad_sch` | in Bomders as `WWD_v2a_PCBWAY` | |
| DersReflowController | `reflow_controller/DersReflowController/DersReflowController/DersReflowController.kicad_sch` | in Bomders as `v1, sent to PCBway with these files` | Moved into `reflow_controller/`; older paths in `CLAUDE.md` are stale |

- The schematic is the source of truth. The BOM CSVs are exports, so check they are newer than the schematic.
- The ATE schematic has no MPN fields. Part numbers are in its spec and in the order estimate below.
- KiCad open = `~*.lck` file next to the project. Reading is fine, don't edit.

## Obsidian

Vault: `C:/Users/ander/Documents/Obsidian/pathless/`. Project notes are under `projects/`.

| Project | Note (under `projects/`) |
|---|---|
| ATE mainboard v2 | `ATE Test and Software/ATE_mainboard_spec_v2.md` (parts have / order lists) |
| Hydroponics controller | `Hidden-Hydroponics/Electronics/Electronics Documentation - Hidden Hydroponics.md` |
| WWD | `WWD/` |

A second vault, `C:/Users/ander/Documents/Obsidian/engineering/`, also exists.

## Order notes

- [2026-12-22: 3 ATE mainboards + 1 hydroponics](orders/2026-12-22_ate-x3_hydro-x1.md)
