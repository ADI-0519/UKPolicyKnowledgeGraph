import pytest

from src.config import CONFIG


@pytest.fixture(autouse=True)
def fixed_collection_window(monkeypatch):
    """The fixtures describe this snapshot, not the day pytest happens to run."""
    monkeypatch.setitem(CONFIG, "date_start", "2026-03-23")
    monkeypatch.setitem(CONFIG, "date_end", "2026-04-22")
