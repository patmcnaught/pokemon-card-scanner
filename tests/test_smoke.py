def test_app_imports_without_recognizer():
    import app.main  # noqa: F401  must not require torch/card_recognizer


def test_cloud_ai_off_by_default(monkeypatch, tmp_path):
    """Lifespan must not construct the paid Claude client unless CLOUD_AI_ENABLED=true."""
    import app.main as m
    import app.services.database as dbmod
    from app.services.database import DatabaseService
    from fastapi.testclient import TestClient

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    monkeypatch.delenv("CLOUD_AI_ENABLED", raising=False)
    monkeypatch.setenv("LOCAL_VISION_ENABLED", "false")
    monkeypatch.setattr(dbmod, "_db_service", DatabaseService(tmp_path / "t.db"))
    built = []
    monkeypatch.setattr(m, "ClaudeVisionService", lambda **kw: built.append(kw))
    with TestClient(m.app):
        pass
    assert built == []
