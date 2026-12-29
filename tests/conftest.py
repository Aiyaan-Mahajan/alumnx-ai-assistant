import os
import tempfile

_dir = tempfile.mkdtemp()
os.environ.update(DATABASE_URL=os.getenv("TEST_DATABASE_URL") or f"sqlite:///{_dir}/test.db", ADMIN_PASSWORD="test-password", SECRET_KEY="test-secret",
                  COOKIE_SECURE="false", GEMINI_API_KEY="", ALUMNX_MCP_URL="", SENTIMENT_QUIET_SECONDS="0",
                  MESSAGES_PER_MINUTE="1000", DAILY_COST_LIMIT_USD="2")

import pytest
from fastapi.testclient import TestClient

from app import config, db, main
from tests import fakes


@pytest.fixture
def models(tmp_path, monkeypatch):
    from app import agent
    monkeypatch.setattr(agent.kb, "_vectors", [[1.0] * 8 for _ in agent.kb.sections])  # do not write a fake cache
    db.Base.metadata.drop_all(db.engine)
    db.init()
    fakes.posted.clear()
    main._recent.clear()
    return fakes.install()


@pytest.fixture
def client(models, monkeypatch):
    monkeypatch.setattr(main, "run_sentiment", lambda: None)
    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def other_client(models, client):
    return TestClient(main.app)
