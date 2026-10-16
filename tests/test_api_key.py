from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import rag_backend.middleware as middleware


def use_settings(monkeypatch: pytest.MonkeyPatch, api_key: str | None, app_env: str) -> None:
    monkeypatch.setattr(
        middleware, "get_settings", lambda: SimpleNamespace(api_key=api_key, app_env=app_env)
    )


@pytest.mark.asyncio
async def test_development_without_key_allows_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    use_settings(monkeypatch, api_key=None, app_env="development")
    assert await middleware.verify_api_key(None) == "development"


@pytest.mark.asyncio
async def test_production_without_key_rejects_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    use_settings(monkeypatch, api_key=None, app_env="production")
    with pytest.raises(HTTPException) as exc:
        await middleware.verify_api_key("anything")
    assert exc.value.status_code == 503

    
@pytest.mark.asyncio
async def test_missing_key_is_401(monkeypatch: pytest.MonkeyPatch) -> None:
    use_settings(monkeypatch, api_key="secret", app_env="development")
    with pytest.raises(HTTPException) as exc:
        await middleware.verify_api_key(None)
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_wrong_key_is_403(monkeypatch: pytest.MonkeyPatch) -> None:
    use_settings(monkeypatch, api_key="secret", app_env="production")
    with pytest.raises(HTTPException) as exc:
        await middleware.verify_api_key("wrong")
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_correct_key_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    use_settings(monkeypatch, api_key="secret", app_env="production")
    assert await middleware.verify_api_key("secret") == "secret"
