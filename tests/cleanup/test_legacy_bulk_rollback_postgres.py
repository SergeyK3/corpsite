"""The legacy bulk result must never report rows from a rolled-back transaction."""

from uuid import uuid4

import pytest
from sqlalchemy import text

from app.db.engine import engine
from app.services.org_units_admin_service import bulk_delete_admin_org_units


def test_bulk_delete_rolls_back_without_reporting_success() -> None:
    suffix = uuid4().hex[:10]
    with engine.begin() as conn:
        conn.execute(text("""SELECT setval(pg_get_serial_sequence('public.org_units','unit_id'),
            (SELECT coalesce(max(unit_id),0)+1 FROM public.org_units),false)"""))
        group_id = conn.scalar(text("SELECT group_id FROM public.deps_group ORDER BY group_id LIMIT 1"))
        actor_id = conn.scalar(text("SELECT user_id FROM public.users ORDER BY user_id LIMIT 1"))
        assert group_id is not None and actor_id is not None
        first_id = conn.scalar(text("""INSERT INTO public.org_units(name,code,group_id)
            VALUES (:name,:code,:group_id) RETURNING unit_id"""),
            {"name": f"rollback first {suffix}", "code": f"rollback_first_{suffix}",
             "group_id": group_id})
        second_id = conn.scalar(text("""INSERT INTO public.org_units(name,code,group_id)
            VALUES (:name,:code,:group_id) RETURNING unit_id"""),
            {"name": f"rollback second {suffix}", "code": f"rollback_second_{suffix}",
             "group_id": group_id})
        conn.execute(text(f"""CREATE FUNCTION analysis_fail_second_{suffix}() RETURNS trigger
            LANGUAGE plpgsql AS $$ BEGIN
              IF OLD.unit_id = {int(second_id)} THEN
                RAISE EXCEPTION 'injected second deletion failure';
              END IF;
              RETURN OLD;
            END $$"""))
        conn.execute(text(f"""CREATE TRIGGER analysis_fail_second_{suffix}
            BEFORE DELETE ON public.org_units FOR EACH ROW
            EXECUTE FUNCTION analysis_fail_second_{suffix}()"""))

    with pytest.raises(Exception, match="injected second deletion failure"):
        bulk_delete_admin_org_units(
            actor_user_id=int(actor_id), unit_ids=[int(first_id), int(second_id)],
        )

    with engine.connect() as conn:
        remaining = conn.execute(text("""SELECT unit_id FROM public.org_units
            WHERE unit_id IN (:first,:second) ORDER BY unit_id"""),
            {"first": first_id, "second": second_id}).scalars().all()
    assert remaining == [first_id, second_id]
