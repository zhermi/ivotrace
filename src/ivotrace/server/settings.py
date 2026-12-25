"""Server settings: command options, ``IVOTRACE_*`` variables, ``config.toml``, defaults.

The configuration file lives in the instance directory, so the instance
directory itself is chosen before the file is read: from the command option,
else ``IVOTRACE_DATA_DIR``, else ``~/.ivotrace``.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from pydantic import Field, ValidationError, field_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)
from sqlalchemy.engine import make_url

ENV_PREFIX = "IVOTRACE_"
CONFIG_FILE = "config.toml"
DATABASE_FILE = "ivotrace.db"


class SettingsError(ValueError):
    """The configuration is invalid; the message says where and how to fix it."""


def default_data_dir() -> Path:
    """Instance directory used when none is given (ADR 0008)."""
    return Path.home() / ".ivotrace"


def _data_dir_from(init_kwargs: dict[str, Any]) -> Path:
    value = init_kwargs.get("data_dir") or os.environ.get(f"{ENV_PREFIX}DATA_DIR")
    return Path(value) if value else default_data_dir()


class _ConfigFileSource(TomlConfigSettingsSource):
    """``config.toml`` of the instance directory; it cannot move the directory itself."""

    def __call__(self) -> dict[str, Any]:
        values = super().__call__()
        if "data_dir" in values:
            raise SettingsError(
                f"{self.toml_file_path}: 'data_dir' cannot be set in the configuration file; "
                f"use --data-dir or {ENV_PREFIX}DATA_DIR"
            )
        return values


class ServerSettings(BaseSettings):
    """Settings of one server instance."""

    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, extra="forbid", frozen=True)

    data_dir: Path = Field(
        default_factory=default_data_dir,
        description="Instance directory: database, configuration file and lock.",
    )
    database_url: str | None = Field(
        default=None,
        description="SQLAlchemy URL; SQLite in the instance directory when not set.",
    )
    host: str = Field(default="127.0.0.1", description="Address the server listens on.")
    port: int = Field(default=8000, ge=1, le=65535, description="TCP port.")
    unsafe_no_auth: bool = Field(
        default=False,
        description="Allow listening on a non-local address although there is no authentication.",
    )

    @field_validator("data_dir")
    @classmethod
    def _absolute_data_dir(cls, value: Path) -> Path:
        return value.expanduser().resolve()

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        init_kwargs = getattr(init_settings, "init_kwargs", {})
        config_file = _data_dir_from(init_kwargs).expanduser() / CONFIG_FILE
        return (init_settings, env_settings, _ConfigFileSource(settings_cls, config_file))

    @property
    def config_file(self) -> Path:
        """Path of the instance's configuration file (it may not exist)."""
        return self.data_dir / CONFIG_FILE

    @property
    def resolved_database_url(self) -> str:
        """Database URL actually used: the setting, or SQLite in the instance directory."""
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.data_dir / DATABASE_FILE).as_posix()}"

    @property
    def display_database_url(self) -> str:
        """Database URL safe to print: the password is masked."""
        url = make_url(self.resolved_database_url)
        if url.get_backend_name() == "sqlite":
            # No credentials, and rendering would percent-encode the path (C%3A/...).
            return self.resolved_database_url
        return url.render_as_string(hide_password=True)


def load_settings(**overrides: Any) -> ServerSettings:
    """Build the settings; ``overrides`` are command options (``None`` means "not given").

    Raises :class:`SettingsError` with a readable message when a value is invalid.
    """
    given = {key: value for key, value in overrides.items() if value is not None}
    try:
        return ServerSettings(**given)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'settings'}: {error['msg']}"
            for error in exc.errors(include_url=False, include_input=False)
        )
        raise SettingsError(f"invalid server settings: {problems}") from None
