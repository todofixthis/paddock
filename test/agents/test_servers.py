import dataclasses
import inspect
from pathlib import Path

import pytest

from paddock.agents.servers import BaseServer, ServerConnection, server_registry

from .renovate_config import REPOSITORY, renovate_matches


class MinimalServer(BaseServer):
    """The least a server must define."""

    SERVER_KEY = "minimal"
    PROTOCOL = "minimal"
    CONTAINER_PORT = 1234

    def get_command(self) -> list[str]:
        return ["serve"]

    def is_ready(self, connection: ServerConnection) -> bool:
        return True


def test_server_registry_holds_the_bundled_servers() -> None:
    """Each bundled server is registered under its key, and nothing else is."""
    assert sorted(server_registry) == ["omnigent", "opencode"]


def test_base_server_defaults() -> None:
    """A server that overrides nothing mounts, builds and exports nothing."""
    server = MinimalServer()
    assert server.get_volumes() == {}
    assert server.get_scratch_volumes() == {}
    assert server.get_build_args() == {}
    assert server.get_env("s") == {}
    assert server.DEFAULT_IMAGE is None
    assert server.REQUIRES_WORKDIR_MOUNT is False


def test_base_server_is_abstract() -> None:
    """BaseServer cannot be instantiated without its abstract methods."""
    with pytest.raises(TypeError):
        BaseServer()  # type: ignore[abstract]


def test_server_connection_is_immutable() -> None:
    """A connection cannot be altered once handed to a client."""
    connection = ServerConnection(
        container_url="http://c:1", host_url="http://h:2", network="n", secret="s"
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        connection.secret = "other"  # type: ignore[misc]


def test_renovate_bumps_each_default_image_as_its_clients_release() -> None:
    """A server image's tag moves with the release its client image installs.

    Renovate reads each bundled server's ``DEFAULT_IMAGE`` tag as a package
    that a bundled Dockerfile pins, at that pin's version, so the two take
    one version after one wait (ADR 028).
    """
    client_pins: dict[str, list[str]] = {}
    for dockerfile in sorted((REPOSITORY / "images").glob("*.Dockerfile")):
        path = dockerfile.relative_to(REPOSITORY).as_posix()
        for name, versions in renovate_matches(path).items():
            client_pins.setdefault(name, []).extend(versions)
    checked = []
    for key in sorted(server_registry):
        server_class = server_registry.get_class(key)
        if server_class.DEFAULT_IMAGE is None:
            continue
        source = Path(inspect.getsourcefile(server_class) or "")
        found = renovate_matches(source.relative_to(REPOSITORY).as_posix())
        tag = server_class.DEFAULT_IMAGE.rpartition(":")[2].removeprefix("v")
        names = [name for name, versions in found.items() if tag in versions]
        assert len(names) == 1, f"no renovate annotation reads {key}'s DEFAULT_IMAGE"
        assert tag in client_pins.get(names[0], []), f"{key}'s tag isn't a client pin"
        checked.append(key)
    assert checked
