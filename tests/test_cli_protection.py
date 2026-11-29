"""Tests for the production‑safety guard in ``app.tasks.cli``.

The guard prevents accidental seeding of demo platform admins on a
production database.  It relies on three checks:

* ``--force`` must be supplied.
* The environment is not recognised as production based on
  ``ENVIRONMENT`` or ``APP_ENV`` variables.
* The database path does not contain a production indicator.

The tests patch the real database initialiser and environment values to
exercise all branches without touching the real database.
"""

import os
import sys
import types
from pathlib import Path

import pytest

from app.tasks import cli

# Helper to run the CLI with a specific argument list.
def run_cli(argv, monkeypatch):
    """Execute :func:`cli.main` with *argv* and capture exit status.

    Returns the ``SystemExit`` exception instance if raised, otherwise
    ``None``.
    """
    # ``sys.argv`` must be patched to simulate command‑line input.
    monkeypatch.setattr(sys, "argv", ["cli"] + argv)
    try:
        cli.main()
    except SystemExit as exc:  # pragma: no cover - exercised by tests
        return exc
    return None


def test_seed_demo_requires_force(monkeypatch):
    """Seeding fails if ``--force`` is omitted.

    The guard prints an error message and exits with status 1.
    """
    # Patch the initializer to avoid actual database work.
    called = []
    monkeypatch.setattr(cli, "initialize_storage", lambda seed_demo=False: called.append(seed_demo))
    # Ensure environment looks non‑production.
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    # Patch the database path to a non‑production path.
    monkeypatch.setattr(cli, "DATABASE_PATH", Path("/tmp/nonprod.db"))
    exit_exc = run_cli(["seed-demo"], monkeypatch)
    assert exit_exc is not None
    assert exit_exc.code == 1
    # The initializer should not have been called.
    assert called == []


def test_seed_demo_production_env_denied(monkeypatch):
    """Guard blocks seeding when environment is production.

    Even with ``--force`` the operation must exit with an error.
    """
    called = []
    monkeypatch.setattr(cli, "initialize_storage", lambda seed_demo=False: called.append(seed_demo))
    # Set a production environment variable.
    monkeypatch.setenv("ENVIRONMENT", "Production")
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setattr(cli, "DATABASE_PATH", Path("/tmp/nonprod.db"))
    exit_exc = run_cli(["seed-demo", "--force"], monkeypatch)
    assert exit_exc is not None and exit_exc.code == 1
    assert called == []


def test_seed_demo_production_path_denied(monkeypatch):
    """Guard blocks seeding when the database path looks like production.

    The check inspects the resolved path for substrings such as ``/prod/``.
    """
    called = []
    monkeypatch.setattr(cli, "initialize_storage", lambda seed_demo=False: called.append(seed_demo))
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    # Simulate a production path.
    monkeypatch.setattr(cli, "DATABASE_PATH", Path("/var/lib/prod.sqlite"))
    exit_exc = run_cli(["seed-demo", "--force"], monkeypatch)
    assert exit_exc is not None and exit_exc.code == 1
    assert called == []


def test_seed_demo_allowed(monkeypatch):
    """Seeding succeeds when ``--force`` is supplied and the environment
    / path are not production.
    """
    called = []
    monkeypatch.setattr(cli, "initialize_storage", lambda seed_demo=False: called.append(seed_demo))
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setattr(cli, "DATABASE_PATH", Path("/tmp/nonprod.db"))
    exit_exc = run_cli(["seed-demo", "--force"], monkeypatch)
    # No exit – success.
    assert exit_exc is None
    # The initializer should be called with ``seed_demo=True``.
    assert called == [True]
