"""Runtime configuration loaded from environment + .env."""
from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Global settings. Values come from env vars and/or a .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="",
        extra="ignore",
    )

    # Claude
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")
    model: str = Field(default="claude-sonnet-4-6", alias="CLAUDEVGARMIN_MODEL")
    planning_model: str = Field(
        default="claude-opus-4-6", alias="CLAUDEVGARMIN_PLANNING_MODEL"
    )

    # Garmin Connect
    garmin_email: str = Field(default="", alias="GARMIN_EMAIL")
    garmin_password: str = Field(default="", alias="GARMIN_PASSWORD")

    # Data paths
    data_dir: Path = Field(default=Path("./data"), alias="CLAUDEVGARMIN_DATA_DIR")

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "athlete.db"

    def ensure_dirs(self) -> None:
        for d in (self.raw_dir, self.processed_dir, self.cache_dir):
            d.mkdir(parents=True, exist_ok=True)


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
        _settings.ensure_dirs()
    return _settings
