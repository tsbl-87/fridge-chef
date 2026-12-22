"""T-186：生产安全默认值校验 + TrustedHost 主机头过滤。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import app


def _secure_kwargs() -> dict[str, str | bool]:
    return {
        "jwt_secret": "x" * 48,
        "app_env": "production",
        "auth_cookie_secure": True,
        "trusted_hosts": "fridgechef.example.com",
        "jwt_expire_minutes": 60,
        "llm_api_key": "",
    }


def test_development_defaults_are_local_and_short_lived() -> None:
    assert Settings.model_fields["jwt_expire_minutes"].default == 60
    assert Settings.model_fields["app_env"].default == "development"
    assert Settings.model_fields["trusted_hosts"].default == "127.0.0.1,localhost,testserver"


def test_production_rejects_unsafe_cookie_ttl_and_host_defaults() -> None:
    with pytest.raises(ValidationError, match="AUTH_COOKIE_SECURE"):
        Settings(**{**_secure_kwargs(), "auth_cookie_secure": False})
    with pytest.raises(ValidationError, match="JWT_EXPIRE_MINUTES"):
        Settings(**{**_secure_kwargs(), "jwt_expire_minutes": 1440})
    with pytest.raises(ValidationError, match="TRUSTED_HOSTS"):
        Settings(**{**_secure_kwargs(), "trusted_hosts": "localhost"})
    with pytest.raises(ValidationError, match="TRUSTED_HOSTS"):
        Settings(**{**_secure_kwargs(), "trusted_hosts": "*"})
    valid = Settings(**_secure_kwargs())
    assert valid.app_env == "production"


def test_untrusted_host_header_is_rejected() -> None:
    client = TestClient(app)
    assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 400
    ok = client.get("/api/health", headers={"host": "testserver"})
    assert ok.status_code == 200
