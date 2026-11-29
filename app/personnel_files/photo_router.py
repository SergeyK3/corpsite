"""Additional photo route for the combined test personnel-files release."""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app.auth import get_current_user
from app.personnel_files import service
from app.personnel_files.access import access
from app.personnel_files.router import request_audit
from app.services.ppr_person_photo_read_service import load_verified_person_photo

router = APIRouter(prefix="/api/personnel-files", tags=["personnel-files"],
                   dependencies=[Depends(request_audit)])


@router.get("/persons/{person_id}/current-photo")
def current_photo(person_id: int, user: dict = Depends(get_current_user)):
    with service.engine.connect() as conn:
        if not access(conn, user, person_id).reviewer:
            raise HTTPException(403, "Недостаточно прав для просмотра фото.")
    content = load_verified_person_photo(person_id, user=user)
    if content is None:
        raise HTTPException(404, "Действующее фото не найдено.")
    return Response(content, media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
