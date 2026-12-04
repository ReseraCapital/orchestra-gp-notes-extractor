"""Web-app configuration API: secrets stay out of responses and out of settings.yaml."""

import pytest
import yaml

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.backend import config_store  # noqa: E402
from app.backend.deps import reload_all  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# keep me\nOTHER_VAR=1\n")
    monkeypatch.setattr(config_store, "ENV_PATH", env)
    monkeypatch.setenv("GP_NOTES_SETTINGS", str(tmp_path / "settings.yaml"))
    reload_all()
    from app.backend.main import app
    yield TestClient(app), tmp_path
    reload_all()


def _minimal(tmp_path) -> dict:
    return {
        "client": {"name": "demo"},
        "paths": {"data_dir": str(tmp_path / "data"), "output_dir": str(tmp_path / "out")},
        "source": {"type": "local", "local": {"directory": str(tmp_path)}},
        "holdings": {"type": "csv", "csv": {"path": str(tmp_path / "h.csv")}},
        "pipeline": {"mode": "both"},
    }


def test_before_setup_uses_template_and_reports_steps(client):
    c, _ = client
    cfg = c.get("/api/config").json()
    assert cfg["exists"] is False and cfg["settings"]["source"]["type"] == "factset"
    status = c.get("/api/config/status").json()
    assert status["ready"] is False
    assert {s["key"] for s in status["steps"]} >= {"settings", "anthropic", "holdings"}


def test_secrets_are_masked_and_written_to_env(client):
    c, tmp = client
    r = c.put("/api/config/secrets", json={"values": {"ANTHROPIC_API_KEY": "sk-ant-abcdefghijklmnop"}})
    assert r.status_code == 200
    row = next(x for x in r.json()["secrets"] if x["key"] == "ANTHROPIC_API_KEY")
    assert row["is_set"] and row["preview"] == "sk-a…mnop"
    assert "abcdefghijkl" not in c.get("/api/config").text
    text = (tmp / ".env").read_text()
    assert "ANTHROPIC_API_KEY=sk-ant-abcdefghijklmnop" in text and "# keep me" in text

    c.put("/api/config/secrets", json={"values": {"ANTHROPIC_API_KEY": None}})
    assert "ANTHROPIC_API_KEY" not in (tmp / ".env").read_text()


def test_unknown_secret_rejected(client):
    c, _ = client
    assert c.put("/api/config/secrets", json={"values": {"PATH": "/evil"}}).status_code == 400


def test_save_settings_forces_env_references(client):
    c, tmp = client
    r = c.put("/api/config/settings", json={"settings": _minimal(tmp)})
    assert r.status_code == 200, r.text
    saved = yaml.safe_load((tmp / "settings.yaml").read_text())
    assert saved["holdings"]["sql"]["url"] == "${HOLDINGS_DB_URL}"
    assert c.get("/api/settings").json()["configured"] is True


def test_literal_secret_in_settings_rejected(client):
    c, tmp = client
    bad = _minimal(tmp)
    bad["holdings"]["sql"] = {"url": "postgresql://user:pw@host/db"}
    r = c.put("/api/config/settings", json={"settings": bad})
    assert r.status_code == 400 and "secret" in r.json()["detail"]


def test_invalid_settings_rejected(client):
    c, tmp = client
    bad = _minimal(tmp)
    bad["pipeline"]["not_a_key"] = 1
    assert c.put("/api/config/settings", json={"settings": bad}).status_code == 400
    assert c.put("/api/config/settings/raw", json={"text": "source: [unclosed"}).status_code == 400


def test_connection_test_reports_failure_cleanly(client):
    c, tmp = client
    c.put("/api/config/settings", json={"settings": _minimal(tmp)})
    r = c.post("/api/config/test/holdings").json()
    assert r["ok"] is False and "not found" in r["message"].lower()
