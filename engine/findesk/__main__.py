"""Ponto de entrada do sidecar: ``python -m findesk --data-dir <pasta>``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from findesk.protocol.server import Server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="findesk-engine", description="Motor local do FinDesk (stdin/stdout JSON-lines).")
    parser.add_argument("--data-dir", required=True, help="Pasta de dados do aplicativo (fornecida pelo aplicativo desktop).")
    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir)
    if not data_dir.is_absolute():
        parser.error("--data-dir deve ser um caminho absoluto")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    Server(data_dir, sys.stdin.buffer, sys.stdout.buffer).serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
