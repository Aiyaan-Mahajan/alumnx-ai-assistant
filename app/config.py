"""All settings come from environment variables. Nothing secret lives in code."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Read a local .env file for development. Real variables win over the file."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


load_dotenv()


def _number(name: str, default: float) -> float:
    return float(os.getenv(name) or default)


GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
ALUMNX_MCP_URL = os.getenv("ALUMNX_MCP_URL", "")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
SECRET_KEY = os.getenv("SECRET_KEY", "")
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{ROOT / 'local.db'}"
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "true").lower() != "false"

# A small model handles routing, resume parsing and sentiment. The larger one
# writes answers and judges job fit, where quality is visible to the user.
MODEL_FAST = os.getenv("MODEL_FAST") or "gemini-3.5-flash-lite"
MODEL_SMART = os.getenv("MODEL_SMART") or "gemini-3.8-flash"
MODEL_EMBED = os.getenv("MODEL_EMBED") or "gemini-embedding-001"

# USD per 1 million tokens (input, output). Estimates: check Google's price page.
PRICES = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-embedding-001": (0.15, 0.0),
}

DAILY_COST_LIMIT_USD = _number("DAILY_COST_LIMIT_USD", 2.0)
MESSAGES_PER_MINUTE = int(_number("MESSAGES_PER_MINUTE", 15))
MAX_MESSAGE_CHARS = 2000
MAX_RESUME_BYTES = 5 * 1024 * 1024
SENTIMENT_QUIET_SECONDS = int(_number("SENTIMENT_QUIET_SECONDS", 180))
