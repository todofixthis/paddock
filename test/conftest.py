import logging
import os
from collections.abc import Iterator
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Isolate each test from real user config and PADDOCK_* env vars.

    Sets $HOME to a clean temp directory and strips XDG_CONFIG_HOME and
    XDG_STATE_HOME so that the default user config path resolves to a
    nonexistent file and the pull log lands under the temp directory, and
    strips any PADDOCK_* vars inherited from the real environment.
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    for key in [k for k in os.environ if k.startswith("PADDOCK_")]:
        monkeypatch.delenv(key)


@pytest.fixture
def cwd(tmp_path: Path) -> Path:
    """A temporary directory standing in for the current working directory."""
    return tmp_path


class _ListHandler(logging.Handler):
    """A logging handler that keeps every record it is given in a list."""

    def __init__(self, records: list[logging.LogRecord]) -> None:
        """Initialises the handler to append to ``records``.

        Args:
            records: The list each emitted record is appended to.
        """
        super().__init__()
        self._records = records

    def emit(self, record: logging.LogRecord) -> None:
        self._records.append(record)


@pytest.fixture
def paddock_log_records() -> Iterator[list[logging.LogRecord]]:
    """The records the ``paddock`` logger emits, without re-enabling logging.

    ``caplog.at_level`` lifts ``logging.disable``, so a ``--quiet`` test that
    used it would see records ``--quiet`` should have silenced. This fixture
    lifts it only before the test, since an earlier ``--quiet`` run leaves
    logging disabled, and leaves the run under test to disable it again.
    """
    records: list[logging.LogRecord] = []
    handler = _ListHandler(records)
    paddock_logger = logging.getLogger("paddock")
    level = paddock_logger.level
    logging.disable(logging.NOTSET)
    paddock_logger.addHandler(handler)
    paddock_logger.setLevel(logging.INFO)
    try:
        yield records
    finally:
        paddock_logger.removeHandler(handler)
        paddock_logger.setLevel(level)
        logging.disable(logging.NOTSET)
