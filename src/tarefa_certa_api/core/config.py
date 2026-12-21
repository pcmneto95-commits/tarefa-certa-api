import json
from functools import lru_cache
from typing import Annotated, Literal, Self, cast

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

MIN_SECRET_KEY_LENGTH = 32
# Valores de exemplo/padrão publicados no repositório: nunca podem assinar tokens
# em produção.
INSECURE_SECRET_KEYS: frozenset[str] = frozenset(
    {
        "dev-secret-key-alterar-em-producao-minimo-32-bytes",
        "troque-esta-chave-secreta-em-producao-por-uma-chave-segura",
    }
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        hide_input_in_errors=True,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "TarefaCerta API"
    app_env: Literal["desenvolvimento", "teste", "producao"] = "desenvolvimento"
    debug: bool = False

    database_url: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5432/tarefa_certa"
    )
    secret_key: str = Field(
        default="dev-secret-key-alterar-em-producao-minimo-32-bytes",
        repr=False,
    )
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7

    idempotency_ttl_hours: int = 24
    cors_origins: Annotated[list[str], NoDecode] = [
        "http://localhost:3000",
        "http://localhost:5173",
    ]
    rate_limit_login: str = "5/minute"
    rate_limit_refresh: str = "30/minute"

    # IA (Gemini). Sem chave, a análise usa só o fallback local offline.
    gemini_api_key: str | None = Field(default=None, repr=False)
    gemini_model: str = Field(default="gemini-2.5-flash", min_length=1, max_length=100)
    gemini_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    ai_max_image_bytes: int = Field(
        default=5 * 1024 * 1024, ge=1024, le=20 * 1024 * 1024
    )
    # Compartilhado por todas as rotas que podem acionar a IA (por usuário).
    rate_limit_ai: str = "10/minute;100/day"

    @field_validator("gemini_api_key", mode="before")
    @classmethod
    def blank_gemini_api_key_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        if isinstance(value, str):
            return value.strip()
        return value

    @model_validator(mode="after")
    def validate_production_secret_key(self) -> Self:
        if self.app_env != "producao":
            return self
        key = self.secret_key.strip()
        if key in INSECURE_SECRET_KEYS or len(key) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(
                "SECRET_KEY insegura para APP_ENV=producao: use uma chave própria "
                f"com no mínimo {MIN_SECRET_KEY_LENGTH} caracteres "
                '(ex.: python -c "import secrets; print(secrets.token_urlsafe(48))").'
            )
        return self

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed: object = json.loads(stripped)
                if isinstance(parsed, list):
                    items = cast(list[object], parsed)
                    return [str(item).strip() for item in items if str(item).strip()]
            return [item.strip() for item in stripped.split(",") if item.strip()]
        if isinstance(value, list):
            items = cast(list[object], value)
            return [str(item).strip() for item in items if str(item).strip()]
        raise ValueError(
            "CORS_ORIGINS deve ser uma lista JSON ou texto separado por vírgulas."
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
