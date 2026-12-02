"""Atomically complete all pending photo and relative proposals for one employee."""
from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text

from app.personnel_files import service as files
from app.personnel_files.access import access
from app.security.personnel_card_edit import require_personnel_card_edit_for_person
from app.services import relative_change_request_service as relatives
from app.services import person_card_change_request_service as cards


def complete(user: dict, person_id: int, decisions: list[dict]) -> dict:
    if not decisions:
        raise HTTPException(422, "Выберите решения по всем заявкам сотрудника.")
    submitted = {(item["kind"], str(item["id"])): item for item in decisions}
    if len(submitted) != len(decisions):
        raise HTTPException(422, "Одна заявка указана несколько раз.")
    if any(item["action"] == "return" and not item["reason"].strip() for item in decisions):
        raise HTTPException(422, "Укажите пояснение для каждой возвращаемой заявки.")

    with files.engine.begin() as conn:
        person = conn.execute(text("SELECT person_id FROM public.persons WHERE person_id=:pid FOR NO KEY UPDATE"),
                              {"pid": person_id}).scalar_one_or_none()
        if person is None:
            raise HTTPException(404, "Сотрудник не найден.")
        photos = [dict(row) for row in conn.execute(text("""SELECT v.version_id AS id,v.revision
            FROM public.personnel_file_versions v JOIN public.personnel_file_sets s USING(set_id)
            WHERE s.person_id=:pid AND s.kind='photo' AND v.state='pending'"""),
            {"pid": person_id}).mappings()]
        requests = [dict(row) for row in conn.execute(text("""SELECT request_id AS id,revision
            FROM public.person_relative_change_requests
            WHERE person_id=:pid AND status='pending'"""), {"pid": person_id}).mappings()]
        card_requests = [dict(row) for row in conn.execute(text("""SELECT request_id AS id,revision
            FROM public.person_card_change_requests WHERE person_id=:pid AND status='pending'"""),
            {"pid": person_id}).mappings()]
        can_review_photos = bool(photos) and access(conn, user, person_id).reviewer
        can_review_card = False
        if requests or card_requests:
            try:
                require_personnel_card_edit_for_person(user, person_id)
                can_review_card = True
            except HTTPException as exc:
                if exc.status_code not in (403, 404):
                    raise

        all_pending = {("photo", str(row["id"])): row["revision"] for row in photos}
        all_pending.update({("relative", str(row["id"])): row["revision"] for row in requests})
        all_pending.update({("card", str(row["id"])): row["revision"] for row in card_requests})
        current = {
            key: revision for key, revision in all_pending.items()
            if (can_review_photos if key[0] == "photo" else can_review_card)
        }
        if set(submitted) & (set(all_pending) - set(current)):
            raise HTTPException(403, "Недостаточно прав для решения по одной из заявок.")
        if set(submitted) != set(current) or any(
            item["expected_revision"] != current[key] for key, item in submitted.items()
        ):
            raise HTTPException(409, "Набор заявок изменился. Обновите карточку и перепроверьте все решения.")

        results = []
        for key in sorted(current):
            item = submitted[key]
            if key[0] == "photo":
                result = files.decide_participating(conn, user, key[1],
                    expected_revision=item["expected_revision"], action=item["action"], reason=item["reason"])
            elif key[0] == "relative":
                result = relatives.decide_participating(conn, user, UUID(key[1]),
                    item["expected_revision"], item["action"], item["reason"])
            else:
                result = cards.decide_participating(conn, user, UUID(key[1]),
                    item["expected_revision"], item["action"], item["reason"])
            results.append({"kind": key[0], "id": key[1],
                "status": result["state"] if key[0] == "photo" else result["status"]})
        return {"person_id": person_id, "results": results,
                "has_remaining_pending": len(all_pending) > len(results)}
