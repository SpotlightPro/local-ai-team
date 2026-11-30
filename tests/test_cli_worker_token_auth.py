"""Tests for the dedicated worker token authentication flow.

These tests exercise the ``app.tasks.cli`` module's ``_validate_worker_token``
function indirectly through the ``main`` CLI entry point.  The worker command
requires two environment variables, ``LOCAL_AI_WORKER_TOKEN`` and
``LOCAL_AI_WORKER_SECRET``.  The tests verify that the CLI correctly rejects
invalid or missing credentials and that a valid token pair results in
``run_worker`` being invoked.

Key constraints respected:

* Production code is never modified – only a new test file is added.
* ``run_worker`` is mocked to avoid any side‑effects such as database access
  or infinite loops.
* The real SQLite database is never touched; no imports or initialisation of
  database helpers are executed.
* Existing tests remain untouched.
"""

import os
import sys
import unittest
from io import StringIO
from contextlib import redirect_stderr
from unittest.mock import patch

# Import the module under test after setting up a minimal environment.
from app.tasks.cli import main, run_worker


class WorkerTokenAuthTests(unittest.TestCase):
    """Test cases for worker token validation.

    The tests manipulate the environment variables to simulate the presence or
    absence of the required tokens.  ``main`` is executed via ``sys.argv``
    manipulation so that the CLI parser selects the ``worker`` sub‑command.
    ``run_worker`` is patched to a ``MagicMock`` to capture the call without
    starting a real worker.
    """

    def _run_main(self, env_vars: dict) -> str:
        """Run ``main`` with the supplied environment variables.

        Parameters
        ----------
        env_vars:
            Mapping of environment variable names to values.  The mapping is
            applied via ``patch.dict`` and cleared after the call.
        Returns
        -------
        str
            The captured stderr output.
        """
        with patch.dict(os.environ, env_vars, clear=True):
            # Ensure that authentication is satisfied without touching the DB.
            with patch.object(sys, "argv", ["cli", "tasks", "worker"]):
                with patch("app.tasks.cli.authenticate", return_value={"user_id": "dummy", "username": "dummy"}):
                    error_output = StringIO()
                    try:
                        with redirect_stderr(error_output):
                            main()
                    except SystemExit as exc:  # CLI exits with status code
                        self.exit_code = exc.code
                    else:
                        self.exit_code = None
                    return error_output.getvalue()

    def test_missing_worker_token(self):
        """No token or secret set should raise a PermissionError."""
        stderr = self._run_main({})
        self.assertEqual(self.exit_code, 1)
        self.assertIn("Valid worker token required", stderr)

    def test_missing_worker_secret(self):
        """Token present but secret missing should also fail."""
        stderr = self._run_main({"LOCAL_AI_WORKER_TOKEN": "foo"})
        self.assertEqual(self.exit_code, 1)
        self.assertIn("Valid worker token required", stderr)

    def test_incorrect_worker_token(self):
        """Mismatched token/secret pair should be rejected."""
        stderr = self._run_main(
            {"LOCAL_AI_WORKER_TOKEN": "token", "LOCAL_AI_WORKER_SECRET": "secret"}
        )
        self.assertEqual(self.exit_code, 1)
        self.assertIn("Invalid worker token", stderr)

    @patch("app.tasks.cli.run_worker")
    def test_valid_worker_token_calls_run_worker(self, mock_run):
        """Matching token and secret results in a call to ``run_worker``."""
        # Use identical values to satisfy the comparison.
        token = "same"
        stderr = self._run_main(
            {"LOCAL_AI_WORKER_TOKEN": token, "LOCAL_AI_WORKER_SECRET": token}
        )
        # ``main`` should exit after invoking the worker.
        self.assertEqual(self.exit_code, 0)
        # The mocked run_worker should have been called once.
        mock_run.assert_called_once_with(poll_interval=3, once=False)
        # No error messages should be printed.
        self.assertEqual(stderr, "")


if __name__ == "__main__":
    unittest.main()
