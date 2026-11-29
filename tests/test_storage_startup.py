
import sqlite3

from pathlib import Path
from unittest.mock import patch

from app.storage import database
from app.storage import migrations
from app.workspaces import service


def setup_storage(tmp_path):
    db_path = tmp_path / "startup.db"
    workspaces_path = tmp_path / "workspaces"

    return db_path, workspaces_path


def test_fresh_database_initializes_completely(tmp_path):
    db_path, workspaces_path = setup_storage(tmp_path)

    with patch.object(database, "DATABASE_PATH", db_path), \
         patch.object(service, "WORKSPACES_DIR", workspaces_path):

        migrations.initialize_storage()

        with database.connect() as db:
            tables = {
                row["name"]
                for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }

            assert "tasks" in tables
            assert "workspaces" in tables
            assert "agent_executions" in tables
            assert "task_results" in tables
            assert "audit_events" in tables

            workspace = db.execute(
                "SELECT root_path FROM workspaces WHERE id='default'"
            ).fetchone()

            assert workspace is not None
            assert workspace["root_path"]

            columns = {
                row["name"]
                for row in db.execute(
                    "PRAGMA table_info(user_sessions)"
                )
            }

            assert "last_activity" in columns


def test_storage_initialization_is_idempotent(tmp_path):
    db_path, workspaces_path = setup_storage(tmp_path)

    with patch.object(database, "DATABASE_PATH", db_path), \
         patch.object(service, "WORKSPACES_DIR", workspaces_path):

        migrations.initialize_storage()
        migrations.initialize_storage()
        migrations.initialize_storage()

        with database.connect() as db:
            count = db.execute(
                "SELECT COUNT(*) FROM workspaces WHERE id='default'"
            ).fetchone()[0]

            assert count == 1


def test_existing_database_receives_missing_migration(tmp_path):
    db_path, workspaces_path = setup_storage(tmp_path)

    # Simulate an older installation with a session table
    # that does not yet have last_activity.
    with sqlite3.connect(db_path) as db:
        db.execute("""
            CREATE TABLE users (
                id TEXT PRIMARY KEY
            )
        """)

        db.execute("""
            CREATE TABLE user_sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT,
                token_hash TEXT,
                expires_at TEXT,
                revoked_at TEXT,
                created_at TEXT
            )
        """)

        db.execute("""
            INSERT INTO users (id) VALUES ('user-1')
        """)

        db.execute("""
            INSERT INTO user_sessions (
                id, user_id, token_hash,
                expires_at, created_at
            )
            VALUES (
                'session-1', 'user-1', 'token',
                '2099-01-01', '2026-01-01'
            )
        """)

    with patch.object(database, "DATABASE_PATH", db_path), \
         patch.object(service, "WORKSPACES_DIR", workspaces_path):

        migrations.initialize_storage()

        with database.connect() as db:
            session = db.execute("""
                SELECT last_activity
                FROM user_sessions
                WHERE id = 'session-1'
            """).fetchone()

            assert session is not None
            assert session["last_activity"] == "2026-01-01"
