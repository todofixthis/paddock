from dataclasses import dataclass
from pathlib import Path
from typing import Any

import filters as f
from filters.base import BaseFilter
from filters_pydantic import PydanticModel

from paddock.config.errors import ConfigError
from paddock.config.filters import Filepath, VolumeSpec
from paddock.config.model import BuildConfig


@dataclass(frozen=True)
class ServerSettings:
    """One server's settings, checked on disk (ADR 019).

    Built only for the server a run chooses: a stale path under a server the
    run does not use must not stop it.
    """

    image: str
    """The image to run."""

    build: BuildConfig | None
    """The ``build`` table with its defaults applied, or ``None`` when unset."""

    port: int | None
    """The host port to publish on loopback, or ``None`` for Docker's choice."""

    volumes: dict[str, VolumeSpec]
    """The configured mounts, keyed by resolved host path."""

    @classmethod
    def from_config(
        cls, settings: dict[str, Any], *, key: str, default_image: str | None
    ) -> "ServerSettings":
        """Check a merged ``agents.<key>.server`` table against the disk.

        Args:
            settings: The merged table, or ``{}`` where none is configured.
                Its host paths are as written; its volume values are cleaned.
            key: The server's registry key, for error messages.
            default_image: The server class's ``DEFAULT_IMAGE``.

        Returns:
            The settings with every host path expanded and resolved.

        Raises:
            ExceptionGroup: One :class:`ConfigError` per problem, each naming
                its path under ``agents.<key>.server``.
        """
        errors: list[ConfigError] = []
        label = f"agents.{key}.server"

        image = settings.get("image", default_image)
        if image is None:
            errors.append(
                ConfigError(
                    f'[{label}.image] No image is set, and server "{key}" has '
                    "no default"
                )
            )

        volumes: dict[str, VolumeSpec] = {}
        for host, spec in settings.get("volumes", {}).items():
            path = cls._host_path(host, Filepath(), f"{label}.volumes.{host}", errors)
            if path is not None:
                volumes[str(path)] = spec

        build = cls._build(settings.get("build"), f"{label}.build", errors)

        if errors:
            raise ExceptionGroup("config validation failed", errors)
        return cls(
            image=str(image),
            build=build,
            port=settings.get("port"),
            volumes=volumes,
        )

    @classmethod
    def _build(
        cls, build: dict[str, Any] | None, label: str, errors: list[ConfigError]
    ) -> BuildConfig | None:
        """Resolve a ``build`` table's paths and apply top-level ``build``'s
        defaults.

        Args:
            build: The configured ``build`` table, or ``None``.
            label: The table's config path, for error messages.
            errors: Collects one error per path or value that fails.

        Returns:
            The table as the model the image source reads, or ``None`` when
            unset or invalid.
        """
        if build is None:
            return None
        table: dict[str, Any] = {
            name: build[name] for name in ("args", "policy") if name in build
        }
        for name, is_dir in (("context", True), ("dockerfile", False)):
            if build.get(name) is not None:
                table[name] = cls._host_path(
                    build[name], Filepath(is_dir=is_dir), f"{label}.{name}", errors
                )
        # Through a FilterRunner, never BuildConfig(...): the entry point
        # catches ConfigError, not pydantic's ValidationError.
        runner = f.FilterRunner(PydanticModel(BuildConfig), table)
        if runner.is_valid():
            validated: BuildConfig = runner.cleaned_data
            return validated
        for key, messages in runner.errors.items():
            for message in messages:
                errors.append(ConfigError(f"[{label}.{key}] {message['message']}"))
        return None

    @staticmethod
    def _host_path(
        value: str, path_filter: BaseFilter[Path], label: str, errors: list[ConfigError]
    ) -> Path | None:
        """Expand, resolve and check one host path.

        Args:
            value: The path as written.
            path_filter: The ``Filepath`` to check it with.
            label: The path's config path, for error messages.
            errors: Collects one error per failed check.

        Returns:
            The resolved path, or ``None`` where it failed.
        """
        runner = f.FilterRunner(f.Unicode | path_filter, value)
        if runner.is_valid():
            return runner.cleaned_data
        for messages in runner.errors.values():
            for message in messages:
                errors.append(ConfigError(f"[{label}] {message['message']}"))
        return None
