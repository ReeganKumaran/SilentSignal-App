import pytest


@pytest.fixture(autouse=True)
def clips_stay_out_of_data(tmp_path, monkeypatch):
    """Alerts in any test render replay clips on a background thread: never into the real data/ folder."""
    from silentsignal.alerts import evidence

    monkeypatch.setattr(evidence, "EVIDENCE_DIR", tmp_path / "evidence")
