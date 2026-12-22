from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from findesk.services.workspace import WorkspaceManager

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic"


@pytest.fixture
def ws(tmp_path: Path) -> Iterator[WorkspaceManager]:
    manager = WorkspaceManager(tmp_path / "data")
    yield manager
    manager.close()


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES
