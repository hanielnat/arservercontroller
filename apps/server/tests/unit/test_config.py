import arservercontroller.core.config as app_config
from arservercontroller.core.config import ProductionConfig
from pydantic_settings import BaseSettings, SettingsConfigDict


def test_config_defaults_to_production_without_environment(monkeypatch):
    class EnvironmentWithoutEnvFile(BaseSettings):
        model_config = SettingsConfigDict(
            case_sensitive=False,
            env_ignore_empty=True,
            env_file=None,
        )

        ENVIRONMENT: str = "production"

    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setattr(app_config, "EnvironmentSettings", EnvironmentWithoutEnvFile)
    app_config.get_config.cache_clear()

    config = app_config.get_config()
    app_config.get_config.cache_clear()

    assert isinstance(config, ProductionConfig)
    assert config.DEBUG is False
