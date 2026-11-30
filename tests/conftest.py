import pytest


@pytest.fixture(autouse=True)
def no_telemetry(monkeypatch: pytest.MonkeyPatch) -> None:
    # Telemetry is opt-out, so tests disable it unless they record it explicitly.
    monkeypatch.setenv("HF_HUB_DISABLE_TELEMETRY", "1")
