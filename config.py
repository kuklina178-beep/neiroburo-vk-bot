"""Configuration loading and validation for the Neiroburo VK bot."""

from dataclasses import dataclass
import os

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    """Runtime settings read from environment variables or a local .env file."""

    vk_token: str
    vk_group_id: int
    admin_vk_id: int
    vk_api_version: str = "5.199"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    gigachat_auth_key: str = ""
    gigachat_scope: str = "GIGACHAT_API_PERS"
    gigachat_model: str = "GigaChat"
    state_db_path: str = "bot_state.db"
    max_history_messages: int = 14


def _require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value


def _require_int_env(name: str) -> int:
    raw = _require_env(name)
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be an integer, got {raw!r}") from exc


def load_settings() -> Settings:
    """Load settings from .env (if present) and process environment."""
    load_dotenv()
    return Settings(
        vk_token=_require_env("VK_TOKEN"),
        vk_group_id=_require_int_env("VK_GROUP_ID"),
        admin_vk_id=_require_int_env("ADMIN_VK_ID"),
        vk_api_version=os.getenv("VK_API_VERSION", "5.199").strip() or "5.199",
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/"),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
        gigachat_auth_key=os.getenv("GIGACHAT_AUTH_KEY", "").strip(),
        gigachat_scope=os.getenv("GIGACHAT_SCOPE", "GIGACHAT_API_PERS").strip() or "GIGACHAT_API_PERS",
        gigachat_model=os.getenv("GIGACHAT_MODEL", "GigaChat").strip() or "GigaChat",
        state_db_path=os.getenv("STATE_DB_PATH", "bot_state.db").strip() or "bot_state.db",
    )
