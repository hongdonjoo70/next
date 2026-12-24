import pytest
from dotenv import dotenv_values
from pydantic import ValidationError

from app.core.config import BACKEND_DIR, Settings

ENV_EXAMPLE = BACKEND_DIR / ".env-example"
REQUIRED_SECRETS = ("OPENAI_API_KEY", "JWT_SECRET_KEY", "ADMIN_PASSWORD")


def _read_example() -> dict[str, str]:
    return {
        key: value
        for key, value in dotenv_values(ENV_EXAMPLE).items()
        if value is not None
    }


def test_env_example_covers_settings_and_loads_with_test_secrets():
    example = _read_example()

    assert set(Settings.model_fields).issubset(example)

    values = {
        **example,
        "OPENAI_API_KEY": "sk-test-only-not-a-real-key",
        "JWT_SECRET_KEY": "pytest-secret-only",
        "ADMIN_PASSWORD": "pytest-password-only",
    }
    settings = Settings(_env_file=None, **values)

    assert settings.OPENAI_DEFAULT_MODEL == example["OPENAI_DEFAULT_MODEL"]
    assert settings.cors_origins_list == ["http://localhost:5173"]
    assert settings.OPENAI_MOCK_MODE is False


@pytest.mark.parametrize("field", REQUIRED_SECRETS)
def test_env_example_required_secrets_remain_unusable_placeholders(field):
    example = _read_example()
    placeholder = example[field]
    assert placeholder

    values = {
        **example,
        "OPENAI_API_KEY": "sk-test-only-not-a-real-key",
        "JWT_SECRET_KEY": "pytest-secret-only",
        "ADMIN_PASSWORD": "pytest-password-only",
        field: placeholder,
    }

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, **values)

    assert field in str(error.value)


def test_env_example_contains_no_usable_credentials():
    example = _read_example()
    credential_fields = [
        key
        for key in example
        if "API_KEY" in key or "SECRET" in key or "PASSWORD" in key
    ]

    assert credential_fields
    assert all(
        not example[field] or not Settings.is_key_configured(example[field])
        for field in credential_fields
    )


def test_env_example_optional_provider_keys_are_not_reported_as_configured():
    example = _read_example()
    values = {
        **example,
        "OPENAI_API_KEY": "sk-test-only-not-a-real-key",
        "JWT_SECRET_KEY": "pytest-secret-only",
        "ADMIN_PASSWORD": "pytest-password-only",
    }
    settings = Settings(_env_file=None, **values)

    providers = {provider["id"]: provider for provider in settings.get_provider_catalog()}
    assert providers["openai"]["api_key_configured"] is True
    assert providers["nvidia"]["api_key_configured"] is False
    assert providers["custom"]["api_key_configured"] is False


def test_env_example_file_loader_keeps_optional_provider_placeholders_unconfigured(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("CUSTOM_AI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_MOCK_MODE", raising=False)

    settings = Settings(
        _env_file=ENV_EXAMPLE,
        OPENAI_API_KEY="sk-test-only-not-a-real-key",
        JWT_SECRET_KEY="pytest-secret-only",
        ADMIN_PASSWORD="pytest-password-only",
    )
    providers = {provider["id"]: provider for provider in settings.get_provider_catalog()}

    assert providers["openai"]["api_key_configured"] is True
    assert providers["nvidia"]["api_key_configured"] is False
    assert providers["custom"]["api_key_configured"] is False
    assert settings.OPENAI_MOCK_MODE is False
