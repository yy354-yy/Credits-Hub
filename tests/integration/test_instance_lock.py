from __future__ import annotations

import pytest

from app.core.errors import ConfigError
from tests.helpers import make_client, prepare


def test_second_instance_on_same_database_is_refused(settings):
    prepare(settings, seed=False)
    with make_client(settings) as first:
        assert first.get("/health/live").status_code == 200
        with pytest.raises(ConfigError):
            with make_client(settings) as second:
                second.get("/health/live")

    # after a clean shutdown the lock is released
    with make_client(settings) as third:
        assert third.get("/health/live").status_code == 200
