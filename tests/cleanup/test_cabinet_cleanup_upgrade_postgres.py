"""Synthetic PostgreSQL checks for the two-stage cabinet cleanup contract."""

from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import create_engine, text

from scripts.ops.upgrade_cabinet_cleanup import run as upgrade_production
from scripts.run_isolated_test_db import _alembic_config, _base_url, _seed_catalogs


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def isolated_database():
    base = _base_url(os.environ.get("TEST_DATABASE_URL", ""))
    name = f"corpsite_test_{uuid4().hex[:12]}_test"
    url = base.set(database=name)
    maintenance = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with maintenance.connect() as conn:
        conn.exec_driver_sql(f"CREATE DATABASE {name}")
    try:
        yield url
    finally:
        with maintenance.connect() as conn:
            conn.exec_driver_sql(f"DROP DATABASE {name} WITH (FORCE)")
        maintenance.dispose()


def _prepare(url, config, revision):
    command.upgrade(config, "h5c6d7e8f9a0")
    _seed_catalogs(url)
    command.upgrade(config, revision)


def _revision(url):
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return conn.scalar(text("SELECT version_num FROM public.alembic_version"))
    finally:
        engine.dispose()


def _assert_application_role_can_archive(url):
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            for table in ("test_employee_history_snapshots", "test_data_marks"):
                row = conn.execute(text("""SELECT pg_get_userbyid(c.relowner),
                    has_table_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,DELETE')
                    FROM pg_class c WHERE c.oid=to_regclass(:table)"""),
                    {"table": f"public.{table}"}).one()
                assert row[0] == conn.scalar(text("SELECT current_user"))
                assert row[1] is True
    finally:
        engine.dispose()


def test_production_two_stage_and_completed_rerun(isolated_database):
    url = isolated_database
    _prepare(url, _alembic_config(url), "selfcardprod002")
    assert _revision(url) == "selfcardprod002"
    upgrade_production(url.render_as_string(hide_password=False), url.database, isolated=True)
    assert _revision(url) == "cleanupcabinet001"
    _assert_application_role_can_archive(url)
    upgrade_production(url.render_as_string(hide_password=False), url.database, isolated=True)
    assert _revision(url) == "cleanupcabinet001"


def test_bridge_resume_refuses_missing_guard(isolated_database):
    url = isolated_database
    config = _alembic_config(url)
    _prepare(url, config, "selfcardprod002")
    command.upgrade(config, "selfcardprod003")
    assert _revision(url) == "selfcardprod003"
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text("""DROP TRIGGER person_relative_change_events_immutable
                ON public.person_relative_change_events"""))
        with pytest.raises(RuntimeError, match="guard is missing"):
            upgrade_production(url.render_as_string(hide_password=False), url.database,
                               isolated=True)
        assert _revision(url) == "selfcardprod003"
        with engine.begin() as conn:
            conn.execute(text("""CREATE TRIGGER person_relative_change_events_immutable
                BEFORE UPDATE OR DELETE ON public.person_relative_change_events
                FOR EACH ROW EXECUTE FUNCTION
                public.guard_test_relative_change_event_cleanup()"""))
        upgrade_production(url.render_as_string(hide_password=False), url.database, isolated=True)
        assert _revision(url) == "cleanupcabinet001"
    finally:
        engine.dispose()


def test_existing_test_line_reconciles_with_production_graph(isolated_database):
    old_dir = os.getenv("CORPSITE_TEST_VERSION_LOCATION")
    test_only_dir = os.getenv("CORPSITE_TEST_ONLY_VERSION_LOCATION")
    if not old_dir or not test_only_dir:
        pytest.skip("A read-only copy of deployed TEST migration sources is required")

    url = isolated_database
    old = _alembic_config(url)
    old.set_main_option("version_locations", str(Path(old_dir).resolve()))
    old.set_main_option("path_separator", "os")
    _prepare(url, old, "td016employeehistory")
    command.upgrade(old, "td023unifiedtestmerge")
    assert _revision(url) == "td023unifiedtestmerge"

    combined = _alembic_config(url)
    combined.set_main_option("version_locations", os.pathsep.join((
        str(ROOT / "alembic/versions"), str(Path(test_only_dir).resolve()),
        str(ROOT / "alembic/test_only_versions"),
    )))
    combined.set_main_option("path_separator", "os")
    assert ScriptDirectory.from_config(combined).get_heads() == [
        "td024cabinetcleanupmerge"]
    command.upgrade(combined, "cleanupcabinet001")
    engine = create_engine(url)
    try:
        # Exercise the TEST-only revision's missing-trigger installation path.
        with engine.begin() as conn:
            conn.execute(text("""DROP TRIGGER person_card_change_events_immutable
                ON public.person_card_change_events"""))
    finally:
        engine.dispose()
    command.upgrade(combined, "td024cabinetcleanupmerge")
    assert _revision(url) == "td024cabinetcleanupmerge"
    _assert_application_role_can_archive(url)
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            for table in ("person_card_change_events", "person_relative_change_events"):
                assert conn.scalar(text("""SELECT is_nullable FROM information_schema.columns
                    WHERE table_schema='public' AND table_name=:table
                      AND column_name='actor_id'"""), {"table": table}) == "YES"
            constraint = conn.scalar(text("""SELECT pg_get_constraintdef(oid) FROM pg_constraint
                WHERE conrelid='public.person_card_change_requests'::regclass
                  AND conname='person_card_change_requests_section_check'"""))
            assert "'general'" in constraint and "'military'" in constraint
    finally:
        engine.dispose()
