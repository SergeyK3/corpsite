"""Official dictionary identities stay outside disposable test-data cleanup."""
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.db.engine import engine
from app.services.medical_specialties_directory_service import create_specialty
from app.services import test_data_cleanup_service as cleanup
from app.services import test_org_unit_cleanup_service as legacy_units
from app.services.protected_cleanup_catalog import (
    OFFICIAL_MEDICAL_SPECIALTY_CODES, PROTECTED_CATALOG_MESSAGE,
)


EVIDENCE = "docs/isolated-official-catalog-protection-01.md"
OFFICIAL = (
    ("MED_32152456D973047C6A7AE8BD", "Терапия"),
    ("MED_9D3E6A719EC814AC156AC7A0", "Общая врачебная практика"),
)


def _specialty(conn, code: str, name: str) -> int:
    existing = conn.scalar(text("SELECT medical_specialty_id FROM medical_specialties WHERE code=:code"),
                           {"code": code})
    if existing is not None:
        return int(existing)
    group_id = conn.scalar(text("SELECT group_id FROM medical_specialty_groups ORDER BY group_id LIMIT 1"))
    return int(conn.scalar(text("""INSERT INTO medical_specialties(group_id,code,name,is_active)
        VALUES (:group,:code,:name,true) RETURNING medical_specialty_id"""),
        {"group": group_id, "code": code, "name": name}))


@pytest.mark.parametrize("code,name", OFFICIAL)
def test_official_specialty_is_protected_without_employee_refs_or_mark(code, name):
    assert code in OFFICIAL_MEDICAL_SPECIALTY_CODES
    with engine.begin() as conn:
        specialty_id = _specialty(conn, code, name)
        actor = int(conn.scalar(text("SELECT user_id FROM users ORDER BY user_id LIMIT 1")))
    supplied = {f"medical_specialty:{specialty_id}": EVIDENCE}
    plan = cleanup.preview("medical_specialty", [specialty_id], supplied)
    item = plan["items"][0]
    assert not plan["can_delete"] and item["protected_catalog"]
    assert PROTECTED_CATALOG_MESSAGE in item["blockers"]
    assert item["needs_evidence"] == [] and item["origin_evidence"] is None
    with pytest.raises(ValueError, match="Штатная позиция классификатора"):
        cleanup.mark(kind="medical_specialty", object_id=specialty_id, actor_user_id=actor,
                     evidence=EVIDENCE, confirmed_test_origin=True)
    with pytest.raises(ValueError, match="Удаление через инструмент очистки"):
        cleanup.delete(kind="medical_specialty", object_ids=[specialty_id],
                       actor_user_id=actor, snapshot_hash=plan["snapshot_hash"],
                       confirmed=True, evidence=supplied)
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM medical_specialties WHERE medical_specialty_id=:id"),
                           {"id": specialty_id}) == 1
        assert conn.scalar(text("""SELECT count(*) FROM test_data_marks
            WHERE object_kind='MEDICAL_SPECIALTY' AND object_id=:id"""),
            {"id": specialty_id}) == 0
        assert cleanup._fk_counts(conn, "medical_specialties", specialty_id) == {}
    # A mark made by an older release must not override the independent catalog.
    with engine.begin() as conn:
        row = dict(conn.execute(text("SELECT * FROM medical_specialties WHERE medical_specialty_id=:id"),
                                {"id": specialty_id}).mappings().one())
        conn.execute(text("""INSERT INTO test_data_marks
            (object_kind,object_id,object_name,object_snapshot_hash,evidence,marked_by_user_id)
            VALUES ('MEDICAL_SPECIALTY',:id,:name,:hash,:evidence,:actor)"""),
            {"id": specialty_id, "name": row["name"], "hash": cleanup._hash(row),
             "evidence": EVIDENCE, "actor": actor})
    marked_plan = cleanup.preview("medical_specialty", [specialty_id], supplied)
    assert not marked_plan["can_delete"]
    assert PROTECTED_CATALOG_MESSAGE in marked_plan["items"][0]["blockers"]
    assert marked_plan["items"][0]["needs_evidence"] == []
    with pytest.raises(ValueError, match="Удаление через инструмент очистки"):
        cleanup.delete(kind="medical_specialty", object_ids=[specialty_id],
                       actor_user_id=actor, snapshot_hash=marked_plan["snapshot_hash"],
                       confirmed=True, evidence=supplied)


def test_official_group_unit_and_classifier_entry_inherit_protection():
    with engine.begin() as conn:
        specialty_id = _specialty(conn, *OFFICIAL[0])
        actor = int(conn.scalar(text("SELECT user_id FROM users ORDER BY user_id LIMIT 1")))
        unit_id = int(conn.scalar(text("SELECT unit_id FROM org_units WHERE code='GENERAL'")))
        edition_id = int(conn.scalar(text("""INSERT INTO certificate_classifier_editions
            (code,title,source_reference,effective_from,created_by)
            VALUES (:code,'Synthetic edition',:source,CURRENT_DATE,:actor)
            RETURNING edition_id"""),
            {"code": f"OFFICIAL_CHECK_{uuid4().hex[:12]}", "source": EVIDENCE, "actor": actor}))
        entry_id = int(conn.scalar(text("""INSERT INTO certificate_classifier_entries
            (edition_id,medical_specialty_id,specialty_code,specialty_name)
            VALUES (:edition,:specialty,'OFFICIAL_CHECK','Synthetic entry') RETURNING entry_id"""),
            {"edition": edition_id, "specialty": specialty_id}))
    for kind, object_id in (("department_group", 1), ("org_unit", unit_id),
                            ("classifier_entry", entry_id)):
        plan = cleanup.preview(kind, [object_id], {f"{kind}:{object_id}": EVIDENCE})
        assert not plan["can_delete"]
        assert plan["items"][0]["needs_evidence"] == []
        assert PROTECTED_CATALOG_MESSAGE in plan["items"][0]["blockers"]
        with pytest.raises(ValueError, match="Штатная позиция классификатора"):
            cleanup.mark(kind=kind, object_id=object_id, actor_user_id=actor,
                         evidence=EVIDENCE, confirmed_test_origin=True)
    legacy_plan = legacy_units.preview_test_org_unit_cleanup(unit_id)
    assert PROTECTED_CATALOG_MESSAGE in legacy_plan["blockers"]
    with pytest.raises(ValueError, match="Штатная позиция классификатора"):
        legacy_units.mark_test_org_unit(unit_id=unit_id, actor_user_id=actor,
                                        confirmed_name=legacy_plan["name"], evidence=EVIDENCE)
    with pytest.raises(ValueError, match="Удаление через инструмент очистки"):
        legacy_units.delete_test_org_unit(unit_id=unit_id, actor_user_id=actor,
                                          snapshot_hash=legacy_plan["snapshot_hash"])


def test_fictional_specialty_remains_deletable():
    with engine.connect() as conn:
        group_id = int(conn.scalar(text("SELECT group_id FROM medical_specialty_groups ORDER BY group_id LIMIT 1")))
        actor = int(conn.scalar(text("SELECT user_id FROM users ORDER BY user_id LIMIT 1")))
    specialty = create_specialty(f"Fictional specialty {uuid4().hex[:12]}", group_id=group_id)
    specialty_id = int(specialty["medical_specialty_id"])
    assert specialty["code"].startswith("MED_")
    assert specialty["code"] not in OFFICIAL_MEDICAL_SPECIALTY_CODES
    supplied = {f"medical_specialty:{specialty_id}": EVIDENCE}
    plan = cleanup.preview("medical_specialty", [specialty_id], supplied)
    assert plan["can_delete"] and not plan["items"][0]["protected_catalog"]
    result = cleanup.delete(kind="medical_specialty", object_ids=[specialty_id],
                            actor_user_id=actor, snapshot_hash=plan["snapshot_hash"],
                            confirmed=True, evidence=supplied)
    assert result["deleted_counts"]["medical_specialties"] == 1
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM medical_specialties WHERE medical_specialty_id=:id"),
                           {"id": specialty_id}) == 0
