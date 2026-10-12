"""Production mode must never start with API authentication silently disabled."""

import pytest

import rag_backend.main as main
from rag_backend.config.settings import Settings

STRONG = "a-real-secret-value-0123456789"


async def run_lifespan(monkeypatch, **env) -> None:
    settings = Settings(**env)
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    async with main.lifespan(main.app):
        pass


async def test_production_without_api_key_refuses_to_start(monkeypatch) -> None:
    with pytest.raises(RuntimeError, match="API_KEY must be set"):
        await run_lifespan(monkeypatch, APP_ENV="production", API_KEY="", AUTH_SECRET_KEY=STRONG)


async def test_production_without_auth_secret_refuses_to_start(monkeypatch) -> None:
    with pytest.raises(RuntimeError, match="AUTH_SECRET_KEY must be set"):
        await run_lifespan(monkeypatch, APP_ENV="production", API_KEY=STRONG, AUTH_SECRET_KEY="")


async def test_production_with_placeholder_secrets_refuses_to_start(monkeypatch) -> None:
    with pytest.raises(RuntimeError, match="placeholder"):
        await run_lifespan(
            monkeypatch,
            APP_ENV="Production",
            API_KEY="change-me-to-a-long-random-string",
            AUTH_SECRET_KEY=STRONG,
        )


async def test_production_with_real_secrets_starts(monkeypatch) -> None:
    await run_lifespan(monkeypatch, APP_ENV="production", API_KEY=STRONG, AUTH_SECRET_KEY=STRONG)


async def test_development_without_secrets_starts(monkeypatch) -> None:
    await run_lifespan(monkeypatch, APP_ENV="development", API_KEY="", AUTH_SECRET_KEY="")


def test_cors_is_off_by_default_and_parses_configured_origins() -> None:
    assert Settings(CORS_ORIGINS="").cors_origin_list == []
    assert Settings(CORS_ORIGINS=" http://a.local , ,http://b.local").cors_origin_list == [
        "http://a.local",
        "http://b.local",
    ]
