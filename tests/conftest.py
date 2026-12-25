import pytest

from dashboard import security


@pytest.fixture(autouse=True)
def _no_real_audit(monkeypatch):
    """Tests never write into the real audit log."""
    monkeypatch.setattr(security, "log", lambda *a, **k: None)
