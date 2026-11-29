"""Regression tests for session inactivity handling with naive timestamps.

The original implementation of :func:`app.auth.service.get_session` performed a
``datetime.utcnow() - last_dt`` where ``last_dt`` was parsed from the
``last_activity`` column.  When the stored timestamp was timezone‑aware (the
default for new sessions) and ``datetime.utcnow()`` was naive, Python raised a
``TypeError``.  This manifested when a database was populated with *naive*
timestamps – e.g. during manual inserts, migrations, or legacy snapshots.

The patch in :mod:`app.auth.service` normalises ``last_dt`` to UTC before
comparison.  These tests exercise that logic by creating two sessions:

1. A session with a *naive* ``last_activity`` timestamp that is still
   considered active.
2. A session with a *naive* ``last_activity`` timestamp that is older than
   :data:`app.auth.service.INACTIVE_MINUTES` and therefore should be
   considered expired.

The tests run against a fresh test database created by
``app.storage.database.initialize_database``.
"""

import datetime
from datetime import timedelta

import pytest
import uuid

from app.auth.service import (
    create_user,
    login,
    get_session,
    INACTIVE_MINUTES,
    hash_password,
)
from app.storage.database import initialize_database, connect
import os


def _create_and_login_user(username: str, password: str, actor_id: str) -> str:
    """Create a user and return an authentication token.

    The helper uses the public API to avoid bypassing any validation logic.
    ``actor_id`` must be an existing active user; the test creates a platform
    admin for this purpose.
    """
    create_user(username, password, workspace_id="default", role="member", actor_id=actor_id)
    token = login(username, password)
    assert token is not None, "Login should succeed for freshly created user"
    return token


def _set_last_activity(token: dict | str, timestamp: str) -> None:
    """Update the ``last_activity`` field for the session identified by ``token``.

    ``token`` may be the string token returned by :func:`login` or the full
    dictionary returned by :func:`get_session`.  The helper extracts the
    token string accordingly.
    """
    if isinstance(token, dict):
        token_value = token["token"]
    else:
        token_value = token
    token_hash = __import__("hashlib").sha256(token_value.encode("utf-8")).hexdigest()
    with connect() as db:
        db.execute(
            "UPDATE user_sessions SET last_activity = ? WHERE token_hash = ?",
            (timestamp, token_hash),
        )
        db.commit()


@pytest.mark.parametrize(
    "age_minutes,expected_valid",
    [
        (0, True),  # fresh timestamp
        (INACTIVE_MINUTES - 1, True),  # just below threshold
        (INACTIVE_MINUTES + 1, False),  # just beyond threshold
    ],
)
def test_get_session_with_naive_last_activity(age_minutes: int, expected_valid: bool):
    """Verify that :func:`get_session` correctly interprets naive timestamps.

    The test creates a user, logs in, then updates the session's
    ``last_activity`` to a naive timestamp that is ``age_minutes`` old.
    ``get_session`` should return a session dictionary when the session is
    still active and ``None`` when it is considered expired.
    """
    # Use a fresh test database for isolation.
    initialize_database()
    # Create a platform admin directly in the database.
    admin_id = str(uuid.uuid4())
    with connect() as db:
        db.execute(
            "INSERT INTO users (id, username, password_hash, platform_role, is_active, created_at, updated_at) VALUES (?, ?, ?, 'platform_admin', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (admin_id, f"admin_{uuid.uuid4().hex[:8]}", hash_password("AdminPass123!")),
        )
        db.commit()
    # Now create a regular user under this admin.
    # Use a unique username for each test invocation to avoid UNIQUE constraint
    unique_username = f"testuser_{uuid.uuid4().hex[:8]}"
    token = _create_and_login_user(unique_username, "Astrongpassword123", actor_id=admin_id)

    # Construct a naive timestamp ``age_minutes`` in the past.
    naive_ts = (
        datetime.datetime.utcnow() - datetime.timedelta(minutes=age_minutes)
    ).isoformat(timespec="seconds")  # no timezone info
    _set_last_activity(token, naive_ts)

    session = get_session(token)
    if expected_valid:
        assert session is not None, "Session should be valid but was returned as None"
        assert session["token"] == token
    else:
        assert session is None, "Session should be expired but was returned as valid"
