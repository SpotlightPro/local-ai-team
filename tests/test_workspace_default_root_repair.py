import os
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from app.storage import database


def test_default_workspace_root_path_repaired(tmp_path: Path) -> None:
    """Verify that :func:`initialize_database` repairs a default workspace
    whose :attr:`root_path` is ``NULL`` or empty.

    The test performs the following steps:
    1. Initialise a fresh database with ``initialize_database`` – this
       creates the default workspace with a valid ``root_path``.
    2. Manually set the ``root_path`` of the ``default`` workspace to ``NULL``.
    3. Call ``initialize_database`` again.
    4. Assert that the ``root_path`` has been repaired to a non‑empty value.
    """

    # Create a temporary database file in the tmp_path fixture
    tmp_file = tmp_path / "db_test.sqlite"
    tmp_file.touch()

    # Patch the database path used by the module
    with patch.object(database, "DATABASE_PATH", tmp_file):
        # First initialisation creates default workspace
        database.initialize_database()

        # Connect and corrupt the root_path
        conn: sqlite3.Connection = database.connect()
        conn.execute("UPDATE workspaces SET root_path = NULL WHERE id = 'default'")
        conn.commit()
        conn.close()

        # Second initialisation should repair the root_path
        database.initialize_database()

        # Verify the root_path is now a non‑empty string
        conn = database.connect()
        row = conn.execute("SELECT root_path FROM workspaces WHERE id = 'default' ").fetchone()
        conn.close()
        assert row is not None, "Default workspace missing after repair"
        assert row["root_path"], "root_path should not be NULL or empty after repair"
