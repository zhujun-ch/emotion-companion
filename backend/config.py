"""Centralized application configuration loaded from environment variables."""
from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv

from backend.security.deployment_access import read_secret

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _resolve_path(base_dir: Path, raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else base_dir / path


@dataclass(frozen=True)
class AppConfig:
    base_dir: Path
    app_env: str
    host: str
    port: int
    db_backend: str
    sqlite_path: Path
    demo_pages_enabled: bool
    demo_data_dir: Path
    demo_db_path: Path
    demo_reviewer_username: str
    demo_reviewer_password: str
    demo_reviewer_password_hash: str
    emotion_model_dir: Path
    emotion_cpu_threads: int
    ollama_base_url: str
    ollama_model: str
    ollama_timeout: float
    chat_reply_timeout: float
    chat_boundary_timeout: float
    ollama_keep_alive: str
    ollama_warmup: bool
    client_url: str
    admin_url: str

    @classmethod
    def from_env(cls, base_dir: Path | None = None, *, load_env: bool = True) -> "AppConfig":
        root = Path(base_dir).resolve() if base_dir is not None else PROJECT_ROOT
        if load_env:
            load_dotenv(root / ".env")

        db_backend = os.getenv("DB_BACKEND", "sqlite").lower()
        if db_backend != "sqlite":
            raise RuntimeError("当前事务去重版本使用 SQLite，请设置 DB_BACKEND=sqlite；MySQL 需独立迁移后启用")

        demo_pages_enabled = os.getenv("ENABLE_DEMO_PAGES") == "1"
        demo_data_dir = _resolve_path(root, os.getenv("DEMO_DATA_DIR", "artifacts"))
        sqlite_path = (
            demo_data_dir / "pages_chat_demo.sqlite3"
            if demo_pages_enabled
            else _resolve_path(root, os.getenv("SQLITE_PATH", "artifacts/demo.sqlite3"))
        )

        return cls(
            base_dir=root,
            app_env=os.getenv("APP_ENV", "development"),
            host=os.getenv("APP_HOST", "127.0.0.1"),
            port=int(os.getenv("APP_PORT", "5000")),
            db_backend=db_backend,
            sqlite_path=sqlite_path,
            demo_pages_enabled=demo_pages_enabled,
            demo_data_dir=demo_data_dir,
            demo_db_path=demo_data_dir / "pages_demo.sqlite3",
            demo_reviewer_username=os.getenv("DEMO_REVIEWER_USERNAME", "admin"),
            demo_reviewer_password=read_secret("DEMO_REVIEWER_PASSWORD"),
            demo_reviewer_password_hash=read_secret("DEMO_REVIEWER_PASSWORD_HASH"),
            emotion_model_dir=_resolve_path(
                root, os.getenv("EMOTION_MODEL_DIR", "artifacts/emotion_macbert_8class")
            ),
            emotion_cpu_threads=int(os.getenv("EMOTION_CPU_THREADS", "4")),
            ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/"),
            ollama_model=os.getenv("OLLAMA_MODEL", "qwen2.5:7b"),
            ollama_timeout=float(os.getenv("OLLAMA_TIMEOUT", "180")),
            chat_reply_timeout=float(os.getenv("CHAT_REPLY_TIMEOUT", "45")),
            chat_boundary_timeout=float(os.getenv("CHAT_BOUNDARY_TIMEOUT", "45")),
            ollama_keep_alive=os.getenv("OLLAMA_KEEP_ALIVE", "30m"),
            ollama_warmup=os.getenv("OLLAMA_WARMUP", "1") != "0",
            client_url=os.getenv("CLIENT_URL", "http://127.0.0.1:5173/").rstrip("/"),
            admin_url=os.getenv("ADMIN_URL", "http://127.0.0.1:5174/"),
        )
