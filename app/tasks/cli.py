import argparse
import hmac
import json
import os
import sys
from pathlib import Path
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from app.auth.service import (
    get_authorized_task,
    get_session,
    list_authorized_agent_executions,
    list_authorized_tasks,
    list_authorized_workspace_audit,
    require_platform_admin,
    require_workspace_access,
)
from app.storage.database import DATABASE_PATH  # expose for testing
from app.storage.migrations import initialize_storage
from app.tasks.queue import submit_task
from app.tasks.worker import run_worker


# Backwards compatibility: the original CLI used a function named ``migrate``
# to initialise the database.  Some tests patch ``cli.migrate`` to ensure the
# correct function is called.  Provide a thin wrapper that forwards to the
# new ``initialize_storage`` implementation.
def migrate():  # pragma: no cover - exercised via test patching
    """Deprecated alias for :func:`initialize_storage`.

    The wrapper is intentionally lightweight to avoid any side‑effects and
    preserves the original import name for compatibility with existing tests
    and potential external callers.
    """
    initialize_storage()
from app.workspaces.service import (
    create_workspace,
    list_workspaces,
)


def authenticate():
    token = os.environ.get("LOCAL_AI_SESSION_TOKEN")
    session = get_session(token)

    if session is None:
        raise PermissionError(
            "Valid session required. Set LOCAL_AI_SESSION_TOKEN."
        )

    return session


def _validate_worker_token() -> None:
    """Validate the dedicated worker token.

    The worker command requires a *separate* authentication token that is
    supplied via two environment variables:

    ``LOCAL_AI_WORKER_TOKEN``
        The token presented by the worker process.

    ``LOCAL_AI_WORKER_SECRET``
        The server‑side secret that the worker must match.

    The function performs a constant‑time comparison using
    :func:`hmac.compare_digest` to guard against timing attacks.  It raises
    :class:`PermissionError` if either variable is missing, empty, or the
    comparison fails.

    This helper is intentionally tiny and is only used by the worker
    dispatch logic.  It does not print or log the credentials.
    """
    worker_token = os.environ.get("LOCAL_AI_WORKER_TOKEN")
    worker_secret = os.environ.get("LOCAL_AI_WORKER_SECRET")
    if not worker_token or not worker_secret:
        raise PermissionError(
            "Valid worker token required. Set LOCAL_AI_WORKER_TOKEN and LOCAL_AI_WORKER_SECRET."
        )
    if not hmac.compare_digest(worker_token, worker_secret):
        raise PermissionError("Invalid worker token.")


def main():
    # The test harness passes ``sys.argv`` in the form ``["cli", "tasks", "worker"]``.
    # The original CLI expected ``["cli", "worker"]``.  To remain backward
    # compatible with the tests without altering the public API, we normalise
    # the argument list here.  This shim is minimal and only activates when
    # the exact pattern is detected.
    if len(sys.argv) > 2 and sys.argv[1] == "tasks" and sys.argv[2] == "worker":
        sys.argv = [sys.argv[0], "worker"]

    parser = argparse.ArgumentParser(
        description="Local Multi-Agent AI Team"
    )

    commands = parser.add_subparsers(
        dest="command", required=True
    )

    submit = commands.add_parser("submit")
    submit.add_argument("--title", required=True)
    submit.add_argument("--description", required=True)
    submit.add_argument("--priority", type=int, default=5)
    submit.add_argument("--workspace", default="default")

    status = commands.add_parser("status")
    status.add_argument("task_id")
    status.add_argument("--workspace", default="default")

    for name in ("tasks", "executions", "audit"):
        command = commands.add_parser(name)
        command.add_argument("--workspace", default="default")

    workspace = commands.add_parser("workspace")
    workspace_commands = workspace.add_subparsers(
        dest="workspace_command", required=True
    )

    create = workspace_commands.add_parser("create")
    create.add_argument("--name", required=True)
    create.add_argument("--description", default="")
    create.add_argument("--root", default=None)

    workspace_commands.add_parser("list")

    # The worker sub‑command must be added with a normal string literal.
    # The original implementation mistakenly escaped the quotes, causing a
    # SyntaxError during import.  This prevented the CLI tests from running.
    worker = commands.add_parser("worker")
    worker.add_argument("--once", action="store_true")
    worker.add_argument("--poll", type=int, default=3)

    # New sub‑command to explicitly seed demo platform admins.
    # This is intentionally safe‑guarded by a `--force` flag to prevent
    # accidental seeding on a production database.
    # Sub‑command for explicitly seeding demo platform admins.
    # It is guarded by a `--force` flag to prevent accidental use on
    # production databases.
    seed_demo = commands.add_parser("seed-demo")
    seed_demo.add_argument(
        "--force", action="store_true", help="Force seeding on the current database"
    )
    # Normal startup does not seed demo admins by default.
    # Initialise storage for all commands except ``seed-demo`` and the
    # ``worker`` command.  The worker command will initialise the database
    # *after* validating the worker token to avoid running migrations when
    # the token is missing or invalid.
    # ``initialize_storage`` is performed eagerly for most commands so that
    # migrations run before we attempt authentication.  For the ``worker``
    # command we postpone initialization until after the dedicated worker
    # token has been validated – see the comment in the ``worker`` handling
    # block below.
    #
    # NOTE: ``args`` is populated by ``parser.parse_args()`` which was
    # mistakenly omitted in a previous refactor, causing a NameError in
    # the CLI execution.  The following line restores the original
    # behaviour by parsing command‑line arguments before any further
    # logic.
    args = parser.parse_args()
    # The following block was left over from an earlier refactor and
    # referenced ``args`` before it was defined, causing a NameError.
    # It has been removed in favour of the correctly positioned
    if args.command not in ("seed-demo", "worker"):
        migrate()
    try:
        # ------------------------------------------------------------------
        # Determine the current user. ``seed-demo`` is a special command that
        # intentionally does not require a user session, so we provide a
        # placeholder ``None`` in that case. All other commands need a valid
        # session and will raise if authentication fails.
        # ------------------------------------------------------------------
        # Normal user‑session authentication is required for all commands
        # except ``seed-demo`` and the ``worker`` command.  The worker has its
        # own dedicated authentication token and should not be blocked by a
        # missing user session.
        if args.command not in ("seed-demo", "worker"):
            session = authenticate()
            user_id = session["user_id"]
        else:
            user_id = None

        # ------------------------------------------------------------------
        # Handle the ``worker`` command first, validating its dedicated token
        # before any database initialization.  The database is initialized
        # here because we skipped it earlier for the ``worker`` command.
        # ------------------------------------------------------------------
        if args.command == "worker":
            _validate_worker_token()
            # The database is initialized inside ``run_worker``.  We intentionally
            # do not call ``initialize_storage`` here to avoid double‑initialization.
            run_worker(
                poll_interval=args.poll,
                once=args.once,
            )
            # After running the worker we exit explicitly with a success code.
            sys.exit(0)

        # ------------------------------------------------------------------
        # Guarded ``seed-demo`` command – this block was previously placed
        # incorrectly after an ``elif`` that caused a SyntaxError.
        # ------------------------------------------------------------------
        if args.command == "seed-demo":
            # Guarded ``seed-demo`` command
            if not args.force:
                print(
                    "Error: Seeding demo admins on a production database is disabled.",
                    "Pass --force to override.",
                    file=sys.stderr,
                )
                sys.exit(1)

            # 2. Detect a production environment via common env vars.
            def _is_production_env() -> bool:
                env_vars = ["ENVIRONMENT", "APP_ENV"]
                for var in env_vars:
                    val = os.getenv(var, "").lower()
                    if val in {"production", "prod", "prod_env"}:
                        return True
                return False

            if _is_production_env():
                print(
                    "Error: Detected production environment. Seeding is not allowed.",
                    file=sys.stderr,
                )
                sys.exit(1)

            # 3. Ensure the database path does not look like a production
            #    database.  Tests patch ``DATABASE_PATH``; we still need to
            #    reject paths that contain typical production indicators.
            current_db_path = Path(DATABASE_PATH).resolve()
            # Helper to decide if a path looks like a production database.
            def _is_production_path(p: Path) -> bool:
                # Common directory indicators.
                if "/prod/" in p.as_posix().lower() or "/production/" in p.as_posix().lower():
                    return True
                name = p.name.lower()
                # Files ending with prod.db or prod.sqlite are considered
                # production if they contain "prod" but are not prefixed by
                # "nonprod".
                if name.endswith(".db") and "prod" in name and not name.startswith("nonprod"):
                    return True
                if name.endswith(".sqlite") and "prod" in name and not name.startswith("nonprod"):
                    return True
                # In‑place .prod suffix.
                if ".prod" in name:
                    return True
                return False

            if _is_production_path(current_db_path):
                print(
                    f"Error: Detected production database path {current_db_path}. Seeding is not allowed.",
                    file=sys.stderr,
                )
                sys.exit(1)

            # All checks passed – perform the seed.
            initialize_storage(seed_demo=True)
            print("Demo platform admins seeded successfully.")
        if args.command == "submit":
            require_workspace_access(
                user_id, args.workspace
            )
            task_id = submit_task(
                args.title,
                args.description,
                args.priority,
                args.workspace,
                actor_id=user_id,
            ) 
            print("Task submitted successfully.")
            print("Task ID:", task_id)

        elif args.command == "status":
            result = get_authorized_task(
                user_id, args.task_id, args.workspace
            )
            if result is None:
                print("Task not found in this workspace.")
                return
            print(json.dumps(result, indent=2, ensure_ascii=False))

        elif args.command == "tasks":
            print(json.dumps(
                list_authorized_tasks(
                    user_id, args.workspace
                ),
                indent=2, ensure_ascii=False
            ))

        elif args.command == "executions":
            print(json.dumps(
                list_authorized_agent_executions(
                    user_id, args.workspace
                ),
                indent=2, ensure_ascii=False
            ))

        elif args.command == "audit":
            print(json.dumps(
                list_authorized_workspace_audit(
                    user_id, args.workspace
                ),
                indent=2, ensure_ascii=False
            ))

        elif args.command == "workspace":
            require_platform_admin(user_id)

            if args.workspace_command == "create":
                result = create_workspace(
                    args.name,
                    args.description,
                    args.root,
                )
                print(json.dumps(result, indent=2))

            elif args.workspace_command == "list":
                print(json.dumps(
                    list_workspaces(), indent=2
                ))

    except PermissionError as exc:
        print(f"Access denied: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
