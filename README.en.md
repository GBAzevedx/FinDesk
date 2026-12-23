# FinDesk

**Local-first, offline personal financial automation for Windows.** Imports spreadsheets (CSV/TSV/TXT/XLSX), reconciles expected payments against received payouts, highlights discrepancies, records manual decisions with a mandatory justification, and exports reports (XLSX, PDF, CSV) — entirely on your computer. The UI is in Brazilian Portuguese and amounts are in BRL.

> **A portfolio project built with vibecoding.** All of the code was written by AI ([Claude Code](https://claude.com/claude-code), by Anthropic) under my direction: I defined the product, the rules and the acceptance criteria, and validated every delivery. See [How this project was built](#how-this-project-was-built).

> **Disclaimer.** FinDesk is an independent personal project. It is **not** an official product of, nor affiliated with, any financial institution. It **does not move money**, access banks, execute payments, or send data to the internet.

![Overview, light theme, fictitious demo data](docs/images/visao-geral-claro.jpg)

![A reconciliation result, dark theme, with the record panel open](docs/images/conciliacao-escuro.jpg)

Screenshots from the visual audit (`npm run test:e2e`), showing the demo environment's fictitious data.

## How this project was built

FinDesk was built with **vibecoding**: development driven in natural language, where the AI writes the code and the person directs the product. The tool was **Claude Code**, Anthropic's coding agent, working on my computer with access to the terminal, the browser and the screen.

**My role**
- Coming up with the idea and writing the specification for each phase, from the first prototype to the 1.0 preparation.
- Setting the rules the code must never break ([CLAUDE.md](CLAUDE.md), in Portuguese): money is never a binary float, no implicit monetary tolerance, nothing ambiguous is converted on its own, original files are never modified, nothing is sent to the internet.
- Deciding priorities and product choices: which AI model to use, what stays out of scope, when to install over the real data.
- Authorizing every sensitive action: installing tools, downloading models, touching personal data, publishing to GitHub.
- Validating deliveries by using the app, and requiring honest status reports (Implemented / Tested / Validated / Partial / Blocked), with no invented results.

**The AI's role**
- Writing the code (Python, TypeScript, Rust), the tests and the documentation.
- Running the tests, opening the app, checking the screens and fixing what it found.
- Recording what was left out and why ([KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md), in Portuguese).

**What the project shows**
- Turning a real need (financial reconciliation) into a clear specification with checkable criteria, such as the [A–D example](#mandatory-example).
- Directing an AI agent on a large project without losing control: about 45,000 lines of application code and 8,000 lines of engine tests, with 144 engine operations, 17 screens and 42 technical documents.
- Requiring verifiable quality: 400 engine tests, 100 frontend tests, end-to-end tests with a visual audit at 7 resolutions and 2 themes, and WCAG AA accessibility.
- Treating security and privacy as requirements: the app does not use the network, the frontend sends tokens instead of file paths, logs hold no sensitive data, and the local AI never runs anything on its own.
- Integrating local AI (Ollama) with clear limits: the numbers always come from the calculation engine, never from the model.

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

`npm run test:engine` (pytest, 400; the real-Ollama tests run only with `FINDESK_REAL_AI=1`) · `npm test` (Vitest, 100) · `npm run test:e2e` (Playwright: full flow, demo isolation, visual audit) · `npm run typecheck` · `npm run lint`.

## Known limitations

- The Rust/Tauri shell compiles (clippy clean, 10 unit tests) and the desktop app was tested by hand: native open/save dialogs, the A–D reconciliation, export, engine restart, and closing the window (engine exits, no orphan). Not yet tested: drag-and-drop, closing during a long reconciliation, and upgrading over an older version. The CI workflow has not been run.
- The installer is unsigned.
- The SQLite database is **not encrypted**.

## License

Not yet chosen by the project owner. No license is granted until then.
