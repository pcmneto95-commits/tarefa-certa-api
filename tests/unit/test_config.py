from pathlib import Path

import pytest

from tarefa_certa_api.core.config import Settings


def test_settings_tem_valores_padrao(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    for var_name in (
        "APP_NAME",
        "APP_ENV",
        "DEBUG",
        "DATABASE_URL",
        "SECRET_KEY",
        "ALGORITHM",
        "ACCESS_TOKEN_EXPIRE_MINUTES",
        "REFRESH_TOKEN_EXPIRE_DAYS",
        "IDEMPOTENCY_TTL_HOURS",
        "CORS_ORIGINS",
    ):
        monkeypatch.delenv(var_name, raising=False)

    settings = Settings()

    assert settings.app_name == "TarefaCerta API"
    assert settings.app_env == "desenvolvimento"
    assert settings.debug is False
    assert settings.algorithm == "HS256"
    assert settings.access_token_expire_minutes == 15
    assert settings.refresh_token_expire_days == 7
    assert settings.idempotency_ttl_hours == 24
    assert settings.cors_origins == ["http://localhost:3000", "http://localhost:5173"]


def test_settings_le_variavel_de_ambiente_e_cors_csv(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("APP_ENV", "teste")
    monkeypatch.setenv(
        "CORS_ORIGINS", "https://app.exemplo.com, https://admin.exemplo.com"
    )

    settings = Settings()

    assert settings.app_env == "teste"
    assert settings.cors_origins == [
        "https://app.exemplo.com",
        "https://admin.exemplo.com",
    ]


def test_settings_aceita_cors_json_e_string_vazia(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CORS_ORIGINS", '["https://a.com", "https://b.com"]')
    settings = Settings()
    assert settings.cors_origins == ["https://a.com", "https://b.com"]

    monkeypatch.setenv("CORS_ORIGINS", "")
    settings_empty = Settings()
    assert settings_empty.cors_origins == []


_STRONG_KEY = "k" * 24 + "Xy9-chave-forte-0123456789"


def test_producao_recusa_secret_key_padrao(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("APP_ENV", "producao")
    monkeypatch.delenv("SECRET_KEY", raising=False)

    with pytest.raises(ValueError, match="SECRET_KEY insegura"):
        Settings()


@pytest.mark.parametrize(
    "key",
    [
        "troque-esta-chave-secreta-em-producao-por-uma-chave-segura",
        "curta",
        "",
    ],
)
def test_producao_recusa_chave_de_exemplo_ou_curta(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, key: str
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("APP_ENV", "producao")
    monkeypatch.setenv("SECRET_KEY", key)

    with pytest.raises(ValueError, match="SECRET_KEY insegura"):
        Settings()


def test_producao_aceita_chave_forte(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("APP_ENV", "producao")
    monkeypatch.setenv("SECRET_KEY", _STRONG_KEY)

    assert Settings().secret_key == _STRONG_KEY


def test_desenvolvimento_continua_aceitando_chave_padrao(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("APP_ENV", "desenvolvimento")
    monkeypatch.delenv("SECRET_KEY", raising=False)

    assert Settings().secret_key


def test_gemini_api_key_vazia_vira_none_e_nao_aparece_no_repr(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    assert Settings().gemini_api_key is None

    monkeypatch.setenv("GEMINI_API_KEY", "  abc-123  ")
    settings = Settings()
    assert settings.gemini_api_key == "abc-123"
    assert "abc-123" not in repr(settings)
    assert settings.secret_key not in repr(settings)
