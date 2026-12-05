from collections.abc import Iterator

import pytest

from .omnigent_fake import OmnigentFake

# The admin account every fake Omnigent server starts with.
ADMIN_USERNAME = "paddock-admin"
ADMIN_PASSWORD = "admin-password-never-shown"


@pytest.fixture
def omnigent() -> Iterator[OmnigentFake]:
    """A running fake Omnigent server holding only its admin account."""
    with OmnigentFake(ADMIN_USERNAME, ADMIN_PASSWORD).running() as server:
        yield server
