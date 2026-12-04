"""Application configuration and environment settings for FinAudit AI."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


def _load_dotenv(env_path: Path) -> None:
    """Load key=value pairs from .env into os.environ if not already set."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")


@dataclass
class Settings:
    """Runtime settings loaded from environment variables."""

    db_path: Path = Path(os.getenv("FINAUDIT_DB_PATH", str(DATA_DIR / "finaudit.db")))
    sample_csv_path: Path = DATA_DIR / "sample_ledger.csv"
    policy_md_path: Path = DATA_DIR / "audit_policy.md"
    approval_limit: float = float(os.getenv("FINAUDIT_APPROVAL_LIMIT", "400000"))
    zscore_threshold: float = float(os.getenv("FINAUDIT_ZSCORE_THRESHOLD", "2.75"))
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "").strip()
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    max_sql_rows: int = 100


settings = Settings()
