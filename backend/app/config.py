from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    app_name: str = "Knowledge Assistant"

    db_host: str = "127.0.0.1"
    db_port: int = 5433
    db_name: str = "knowledge_assistant"
    db_user: str = "ka_app"
    db_password: str

    pg_admin_user: str = "postgres"
    pg_admin_password: str = ""

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.1:8b"
    ollama_num_ctx: int = 16384          # context window; Ollama's default is too small for tools + schema
    ollama_keep_alive: str = "24h"       # keep the model loaded (Ollama unloads after 5 idle minutes by default)
    # gpt-oss reasoning effort: low | medium | high ("" = model default). "low" was ~25% faster
    # but skipped steps (guessed table names, left out a requested change): eval 12/13 vs 13/13.
    ollama_reasoning: str = "medium"
    # Thinking for other models that support it (e.g. gemma4): on | off ("" = model default).
    # gemma4:26b with thinking took ~3x longer per answer on this laptop.
    ollama_think_other: str = ""
    ollama_warmup: bool = True           # load the default model when the server starts
    agent_max_tool_rounds: int = 8       # stop after this many model -> tool round trips

    data_dir: str = "data/files"
    max_upload_mb: int = 25

    cors_origins: str = "http://localhost:5173"

    # Built React app (npm run build). Served by FastAPI when it exists, so one server runs everything.
    serve_frontend: bool = True
    frontend_dist: str = "frontend/dist"

    @property
    def frontend_path(self) -> Path:
        path = Path(self.frontend_dist)
        return path if path.is_absolute() else PROJECT_DIR / path

    @property
    def database_url(self) -> str:
        """SQLAlchemy URL for the application role."""
        return (
            f"postgresql+psycopg://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def psycopg_conninfo(self) -> str:
        """Plain psycopg connection string (used by the LangGraph checkpointer)."""
        return (
            f"host={self.db_host} port={self.db_port} dbname={self.db_name} "
            f"user={self.db_user} password={self.db_password}"
        )

    @property
    def data_path(self) -> Path:
        path = Path(self.data_dir)
        return path if path.is_absolute() else PROJECT_DIR / path

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
