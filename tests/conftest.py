"""Pytest configuration and shared fixtures."""
from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    """Directory containing HTML fixtures used by parser tests."""
    return FIXTURES_DIR


@pytest.fixture
def load_fixture():
    """Return a callable that loads a fixture file as text by relative path."""

    def _load(rel_path: str) -> str:
        path = FIXTURES_DIR / rel_path
        if not path.is_file():
            raise FileNotFoundError(f"Fixture not found: {path}")
        return path.read_text(encoding="utf-8")

    return _load
