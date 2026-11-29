"""Upgrade the deployed self-card database to guarded cabinet cleanup.

Production: set DATABASE_URL and provide the expected database name plus both
local health URLs. An interrupted first stage can be resumed safely.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


ROOT = Path(__file__).resolve().parents[2]
FIRST = "selfcardprod003"
FINAL = "cleanupcabinet001"


def _revision(conn) -> str:
    rows = conn.execute(text("SELECT version_num FROM public.alembic_version")).scalars().all()
    if len(rows) != 1:
        raise RuntimeError(f"Expected exactly one Alembic revision, found {len(rows)}")
    return str(rows[0])


def _guard(conn, table: str) -> tuple[str, str]:
    row = conn.execute(text("""SELECT p.proname,pg_get_functiondef(p.oid)
        FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
        WHERE t.tgrelid=to_regclass(:table)
          AND t.tgname=:trigger AND t.tgenabled='O'"""), {
        "table": f"public.{table}", "trigger": f"{table}_immutable",
    }).one_or_none()
    if row is None:
        raise RuntimeError(f"Enabled history guard is missing: {table}")
    return str(row[0]), str(row[1])


def _column_nullable(conn, table: str) -> str:
    value = conn.scalar(text("""SELECT is_nullable FROM information_schema.columns
        WHERE table_schema='public' AND table_name=:table AND column_name='actor_id'"""),
        {"table": table})
    if value is None:
        raise RuntimeError(f"Historical actor column is missing: {table}")
    return str(value)


def _initial_schema(conn) -> None:
    for table in ("person_card_change_requests", "person_card_change_events",
                  "person_relative_change_events", "test_employee_deletion_audit"):
        if conn.scalar(text("SELECT to_regclass(:table)"),
                       {"table": f"public.{table}"}) is None:
            raise RuntimeError(f"Production baseline table is missing: {table}")
    for table in ("person_card_change_events", "person_relative_change_events"):
        if _column_nullable(conn, table) != "NO":
            raise RuntimeError(f"Unexpected production actor nullability: {table}")
    if _guard(conn, "person_relative_change_events")[0] != "personnel_file_events_immutable":
        raise RuntimeError("Unexpected production relative-event trigger")


def _bridge_schema(conn) -> None:
    name, definition = _guard(conn, "person_relative_change_events")
    if name != "guard_test_relative_change_event_cleanup" or "append only" not in definition:
        raise RuntimeError("Preliminary relative-event guard is absent or incorrect")
    if _column_nullable(conn, "person_relative_change_events") != "NO":
        raise RuntimeError("Bridge unexpectedly changed relative actor nullability")


def _final_schema(conn) -> None:
    if _revision(conn) != FINAL:
        raise RuntimeError("Final Alembic revision is missing")
    for table in ("test_employee_history_snapshots", "test_data_marks"):
        if conn.scalar(text("SELECT to_regclass(:table)"),
                       {"table": f"public.{table}"}) is None:
            raise RuntimeError(f"Cleanup table is missing: {table}")
    for table, expected in (
        ("person_card_change_events", "guard_test_card_change_event_cleanup"),
        ("person_relative_change_events", "guard_test_relative_change_event_cleanup"),
    ):
        if _column_nullable(conn, table) != "YES":
            raise RuntimeError(f"Historical actor cannot be archived: {table}")
        name, definition = _guard(conn, table)
        if name != expected or not all(token in definition for token in (
            "test_employee_cleanup_deletion_id", "test_employee_history_snapshots",
            "row_snapshot", "disposition", "DELETE", "UPDATE",
        )):
            raise RuntimeError(f"History guard is incomplete: {table}")
    check = conn.scalar(text("""SELECT pg_get_constraintdef(oid) FROM pg_constraint
        WHERE conrelid='public.person_card_change_requests'::regclass
          AND conname='person_card_change_requests_section_check'""")) or ""
    if not all(f"'{section}'" in check for section in ("general", "military")):
        raise RuntimeError("Card request general/military sections are missing")


def _health(url: str, label: str) -> None:
    try:
        with urlopen(url, timeout=10) as response:
            if not 200 <= response.status < 300:
                raise RuntimeError(f"{label} returned HTTP {response.status}")
    except HTTPError as exc:
        raise RuntimeError(f"{label} returned HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError(f"{label} is unreachable: {type(exc.reason).__name__}") from exc
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"{label} health check failed: {type(exc).__name__}") from exc


def run(database_url: str, expected_db: str, *, isolated: bool = False,
        backend_health_url: str | None = None,
        frontend_url: str | None = None) -> None:
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql" or url.database != expected_db:
        raise RuntimeError("Database URL does not match the expected PostgreSQL database")
    if isolated:
        if url.host not in {"localhost", "127.0.0.1"} or not re.fullmatch(
            r"corpsite_test_[0-9a-f]{12}_test", expected_db):
            raise RuntimeError("Isolated mode requires a generated loopback test database")
    elif not backend_health_url or not frontend_url:
        raise RuntimeError("Both application health URLs are required")

    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url",
                           url.render_as_string(hide_password=False).replace("%", "%%"))
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.connect() as conn:
            if conn.scalar(text("SELECT current_database()")) != expected_db:
                raise RuntimeError("Connected to an unexpected database")
            revision = _revision(conn)
            if revision == "selfcardprod002":
                _initial_schema(conn)
            elif revision == FIRST:
                _bridge_schema(conn)
            elif revision == FINAL:
                _final_schema(conn)
            else:
                raise RuntimeError(f"Unsupported starting Alembic revision: {revision}")

        if revision == "selfcardprod002":
            print("stage 1: applying selfcardprod003", flush=True)
            command.upgrade(config, FIRST)
            with engine.connect() as conn:
                if _revision(conn) != FIRST:
                    raise RuntimeError("Stage 1 did not reach selfcardprod003")
                _bridge_schema(conn)
        if revision != FINAL:
            with engine.connect() as conn:
                if _revision(conn) != FIRST:
                    raise RuntimeError("Stage 2 requires a completed first stage")
                _bridge_schema(conn)
            print("stage 2: applying cleanupcabinet001", flush=True)
            command.upgrade(config, FINAL)
        with engine.connect() as conn:
            _final_schema(conn)
        print("database: final schema verified", flush=True)
        if not isolated:
            _health(backend_health_url, "backend")
            _health(frontend_url, "frontend")
            print("application: backend and frontend healthy", flush=True)
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url-env", default="DATABASE_URL")
    parser.add_argument("--expected-db", required=True)
    parser.add_argument("--backend-health-url")
    parser.add_argument("--frontend-url")
    parser.add_argument("--isolated", action="store_true")
    args = parser.parse_args()
    raw = os.getenv(args.database_url_env)
    if not raw:
        parser.error(f"{args.database_url_env} is not set")
    try:
        run(raw, args.expected_db, isolated=args.isolated,
            backend_health_url=args.backend_health_url,
            frontend_url=args.frontend_url)
    except Exception as exc:
        # Do not print the URL or SQL parameters, which may contain secrets.
        detail = str(exc).splitlines()[0] if isinstance(exc, RuntimeError) else type(exc).__name__
        print(f"STOPPED: {detail}", file=sys.stderr, flush=True)
        return 2
    print("COMPLETE: cabinet cleanup migration verified", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
