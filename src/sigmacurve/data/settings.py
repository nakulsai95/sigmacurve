"""Runtime settings for the data layer, overridable via SIGMACURVE_* environment variables."""

from __future__ import annotations

from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Locations of the data root (outside the repo) and of credentials."""

    model_config = SettingsConfigDict(env_prefix="SIGMACURVE_")

    data_root: Path = Path("D:/sigmacurve-data")
    secrets_dir: Path = Path("D:/sigmacurve-secrets")

    @field_validator("data_root")
    @classmethod
    def _data_root_is_absolute(cls, value: Path) -> Path:
        # A relative root would resolve against the working directory, typically the repo.
        # On non-Windows hosts the D:/ default is relative too, so SIGMACURVE_DATA_ROOT
        # must be set there.
        if not value.is_absolute():
            raise ValueError(f"data_root must be an absolute path, got {str(value)!r}")
        return value
