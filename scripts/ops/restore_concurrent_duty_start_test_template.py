"""Restore the reviewed simple concurrent-duty order template on TEST only."""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import text

from app.db.engine import engine
from scripts.transfer_personnel_templates import FIELDS, validate_bundle


def main() -> None:
    if engine.url.database not in {"corpsite_hire_accept_20261120_test", "corpsite_concurrent_flow_test"}:
        raise RuntimeError("Only the named TEST database or its isolated flow copy is allowed")
    bundle_path = Path(__file__).resolve().parents[2] / "reference-data/personnel-templates/transfer-181e750e.json"
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    validate_bundle(bundle)
    entry = next(e for e in bundle["entries"] if e["key"] == "9")
    ident, version = entry["identity"], entry["version"]
    assert ident["item_type_code"] == "CONCURRENT_DUTY_START"
    assert ident["name_ru"] == "О совмещении (простой, как по доп ставке)"
    assert version["status"] == "PUBLISHED" and ident["is_default"] is True
    with engine.begin() as conn:
        conn.execute(text("LOCK TABLE public.personnel_order_templates, public.personnel_order_template_versions IN SHARE ROW EXCLUSIVE MODE"))
        existing = conn.execute(text("""
            SELECT template_id FROM public.personnel_order_templates
            WHERE item_type_code='CONCURRENT_DUTY_START'
        """)).scalars().all()
        if existing:
            if len(existing) != 1:
                raise RuntimeError("Concurrent-duty templates already exist; review before restoring")
            row = conn.execute(text("""
                SELECT t.template_id,t.name_ru,t.name_kk,t.is_default,v.template_version_id,
                       v.version_number,v.status,v.based_on_built_in,
                       v.title_ru,v.title_kk,v.preamble_ru,v.preamble_kk,
                       v.body_template_ru,v.body_template_kk,v.basis_template_ru,v.basis_template_kk
                FROM public.personnel_order_templates t
                JOIN public.personnel_order_template_versions v USING(template_id)
                WHERE t.template_id=:id
            """), {"id": existing[0]}).mappings().all()
            if (len(row) != 1 or row[0]["name_ru"] != ident["name_ru"] or
                    row[0]["name_kk"] != ident["name_kk"] or row[0]["is_default"] is not True or
                    row[0]["version_number"] != entry["source"]["version_number"] or
                    row[0]["status"] != "PUBLISHED" or
                    row[0]["based_on_built_in"] != version["based_on_built_in"] or
                    any(row[0][field] != version["texts"][field] for field in FIELDS)):
                raise RuntimeError("Existing concurrent-duty template differs from reviewed bundle")
            print(f"existing_template_id={row[0]['template_id']} version_id={row[0]['template_version_id']}")
            return
        actor = conn.execute(text("SELECT user_id FROM public.users WHERE user_id=7 AND is_active IS TRUE")).scalar_one()
        template_id = conn.execute(text("""
            INSERT INTO public.personnel_order_templates
              (item_type_code,name_ru,name_kk,is_default,created_by_user_id)
            VALUES (:code,:ru,:kk,TRUE,:actor) RETURNING template_id
        """), {"code": ident["item_type_code"], "ru": ident["name_ru"],
               "kk": ident["name_kk"], "actor": actor}).scalar_one()
        version_id = conn.execute(text("""
            INSERT INTO public.personnel_order_template_versions
              (template_id,item_type_code,version_number,status,title_ru,title_kk,
               preamble_ru,preamble_kk,body_template_ru,body_template_kk,
               basis_template_ru,basis_template_kk,based_on_built_in,
               created_by_user_id,updated_by_user_id,published_at,published_by_user_id)
            VALUES (:template_id,:code,:number,'PUBLISHED',:title_ru,:title_kk,
                    :preamble_ru,:preamble_kk,:body_template_ru,:body_template_kk,
                    :basis_template_ru,:basis_template_kk,:built_in,:actor,:actor,now(),:actor)
            RETURNING template_version_id
        """), {**version["texts"], "template_id": template_id,
               "code": ident["item_type_code"], "number": entry["source"]["version_number"],
               "built_in": version["based_on_built_in"], "actor": actor}).scalar_one()
        print(f"created_template_id={template_id} version_id={version_id}")


if __name__ == "__main__":
    main()
