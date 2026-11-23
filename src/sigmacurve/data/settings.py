"""Runtime settings for the data layer, overridable via SIGMACURVE_* environment variables."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Locations of the data root (outside the repo) and of credentials."""

    model_config = SettingsConfigDict(env_prefix="SIGMACURVE_")

    data_root: Path = Path("D:/sigmacurve-data")
    secrets_dir: Path = Path("D:/sigmacurve-secrets")
