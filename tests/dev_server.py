"""Run the app with fake AI and fake jobs to work on the interface without keys: python -m tests.dev_server"""
import os
import tempfile

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/dev.db"
os.environ.update(ADMIN_PASSWORD="dev", SECRET_KEY="dev", COOKIE_SECURE="false", SENTIMENT_QUIET_SECONDS="0")

import uvicorn

from app import agent, main
from tests import fakes

fakes.install()
agent.kb._vectors = [[1.0] * 8 for _ in agent.kb.sections]
uvicorn.run(main.app, port=int(os.getenv("PORT", "8000")), log_level="warning")
