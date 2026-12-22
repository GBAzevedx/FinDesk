# FinDesk

**Local-first, offline personal financial automation for Windows.** Imports spreadsheets (CSV/TSV/TXT/XLSX), reconciles expected payments against received payouts, highlights discrepancies, records manual decisions with a mandatory justification, and exports reports (XLSX, PDF, CSV) — entirely on your computer. The UI is in Brazilian Portuguese and amounts are in BRL.

> **Disclaimer.** FinDesk is an independent personal project. It is **not** an official product of, nor affiliated with, any financial institution. It **does not move money**, access banks, execute payments, or send data to the internet.

![Overview, light theme, fictitious demo data](docs/images/visao-geral-claro.jpg)

![A reconciliation result, dark theme, with the record panel open](docs/images/conciliacao-escuro.jpg)

Screenshots from the visual audit (`npm run test:e2e`), showing the demo environment's fictitious data.

## Status

| Area | Status |
|---|---|
| CSV/TSV/TXT/XLSX import (encoding, delimiter and header detection) | Implemented and tested |
| Deterministic reconciliation (id + amount; + date; amount + date window) | Implemented and tested |
| Fees (column, basis points, fixed) with explicit rounding | Implemented and tested |
| Manual decisions with justification, append-only audit trail | Implemented and tested |
| XLSX / PDF / CSV export, validated after writing | Implemented and tested |
| Dashboard, reports, history | Implemented and tested (E2E) |
| Isolated demo workspace with 100% synthetic data | Implemented and tested (E2E) |
| Light/dark themes, 1024×768 – 2560×1440, WCAG AA (axe: 0 violations) | Visually validated |
| Spreadsheets: 20 tools (merge, split, duplicates, standardize, filter, group, lookups, SUMIF, compare, convert) | Implemented and tested; "group and total" visually validated |
| Transactions, Expenses and Benefits | Implemented, tested and visually validated with simulated data |
| Documents (merge, split, compress and rotate PDFs; images to PDF; text and tables) | Implemented and tested; OCR blocked (no Tesseract) |
| Automations (manual, scheduled, folder, after another flow; 8 templates) | Implemented, tested and visually validated; run only while the app is open |
| Backup and restore | Implemented and tested |
| Tauri 2 desktop shell (Rust) | Implemented · tested (`cargo test` 10/10) · tested by hand in the desktop app (version 0.1) |
| Windows installer (NSIS, `FinDesk_0.1.0_x64-setup.exe`, 23.4 MiB) | Install and uninstall tested in isolation, user data left intact; the installed app was opened over the personal data (after a backup) and the A–D example checked |
| **Local AI assistant (Ollama, optional, off by default)**: streaming chat with history; explains spreadsheets, reconciliations and records using numbers computed by the engine; PDF/TXT/CSV/XLSX documents with page/line citations; validated action plans that never run on their own | Implemented · tested (fake Ollama + 5 real tests with qwen3:4b) · visually validated. Fast, Balanced and Deep profiles; 25–60 s per answer on Balanced on the owner's PC ([benchmarks](docs/AI_BENCHMARKS.md), in Portuguese) |

The AI assistant only talks to the **local Ollama** at `127.0.0.1:11434`: no external APIs, no paid services, nothing sent to the internet. It never confirms reconciliations, changes amounts or runs commands.

## Mandatory example

A (100.00, fee 2.00, payout 98.00) → **reconciled** · B (250.00 vs 240.00, no fee) → **amount mismatch −10.00** · C (80.00, no payout) → **pending** · D (150.00, two identical payouts) → **duplicate**.

## Run (development)

Requirements: Windows 10/11, Node.js 22+, Python 3.12+.

```powershell
npm ci
```

```powershell
python -m venv engine\.venv
```

```powershell
engine\.venv\Scripts\python -m pip install -r engine\requirements-dev.txt
```

```powershell
npm run dev
```

Then open `http://127.0.0.1:1420`.

## Tests

`npm run test:engine` (pytest, 160; the 5 real-Ollama tests run only with `FINDESK_REAL_AI=1`) · `npm test` (Vitest, 30) · `npm run test:e2e` (Playwright: full flow, demo isolation, visual audit) · `npm run typecheck` · `npm run lint`.

## Known limitations

- The Rust/Tauri shell compiles (clippy clean, 10 unit tests) and the desktop app was tested by hand: native open/save dialogs, the A–D reconciliation, export, engine restart, and closing the window (engine exits, no orphan). Not yet tested: drag-and-drop, closing during a long reconciliation, and upgrading over an older version. The CI workflow has not been run.
- The installer is unsigned.
- The SQLite database is **not encrypted**.

## License

Not yet chosen by the project owner. No license is granted until then.
