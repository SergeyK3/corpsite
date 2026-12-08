# FILE: app/main.py
from __future__ import annotations

from datetime import date
from typing import Dict, Any, List

import app.config  # noqa: F401 — load .env before other app imports

from app.config import cors_allowed_origins, is_prod_env, validate_production_secrets

validate_production_secrets()

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.openapi.utils import get_openapi
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.errors import raise_error, ErrorCode
from app.security.documentation_viewer import enforce_documentation_request

from app.db.engine import engine
from app.meta import router as meta_router
from app.api.table_export_routes import router as table_export_router
from app.tasks import router as tasks_router
from app.task_events import router as task_events_router
from app.tg_bind import router as tg_bind_router
from app.tg_bot_internal_router import router as tg_bot_internal_router
from app.directory import router as directory_router
from app.auth import router as auth_router  # /auth/login, /auth/me
from app.auth import get_current_user
from app.security.directory_scope import is_privileged

# regular tasks
from app.services.regular_tasks_router import router as internal_regular_tasks_router
from app.directory.employee_onboarding_internal_routes import router as onboarding_internal_router
from app.services.regular_tasks_public_router import router as regular_tasks_public_router
from app.api.regular_tasks import router as regular_tasks_router  # /regular-task-runs, /regular-task-runs/{run_id}/items, /import-xlsx
from app.api.admin_router import router as admin_router
from app.api.openai_integration_admin_router import router as openai_integration_admin_router
from app.api.manual_batch_delete_routes import router as manual_batch_delete_router
from app.api.personnel_admin_router import router as personnel_admin_router
from app.api.personnel_settings_router import router as personnel_settings_router
from app.api.personnel_migration_router import router as personnel_migration_router
from app.api.ppr_stage0_cohort_router import router as ppr_stage0_cohort_router
from app.api.ppr_stage1_general_router import router as ppr_stage1_general_router
from app.api.ppr_stage2_education_router import router as ppr_stage2_education_router
from app.api.ppr_stage3_training_router import router as ppr_stage3_training_router
from app.api.ppr_migration_status_router import router as ppr_migration_status_router
from app.api.ppr_router import router as ppr_router
from app.api.ppr_self_router import router as ppr_self_router
from app.api.person_card_change_request_router import router as person_card_change_request_router
from app.api.relative_change_request_router import router as relative_change_request_router
from app.personnel_files.photo_router import router as personnel_photo_router
from app.api.ppr_self_orders_router import router as ppr_self_orders_router
from app.api.ppr_self_orders_router import public_router as ppr_self_orders_public_router
from app.api.ppr_self_applications_router import router as ppr_self_applications_router
from app.api.ppr_command_router import router as ppr_command_router
from app.api.ppr_card_command_router import router as ppr_card_command_router
from app.api.ppr_general_identity_correction_router import router as ppr_general_identity_correction_router
from app.api.personnel_verification_router import router as personnel_verification_router
from app.api.personnel_intake_public_router import router as personnel_intake_public_router
from app.api.personnel_intake_tenure_router import router as personnel_intake_tenure_router
from app.operational_orders.router import router as operational_orders_router
from app.incoming_information.router import router as incoming_information_router
from app.internal_memos.router import router as internal_memos_router
from app.internal_memos.resolutions import resolution_router as internal_memo_resolution_router, task_router as internal_memo_task_router
from app.internal_memos.results import task_result_router as internal_memo_task_result_router, result_router as internal_memo_result_router
from app.internal_memos.diagnostics import router as internal_memo_diagnostics_router
from app.internal_memos.review_chain import router as internal_memo_review_chain_router
from app.internal_memos.order_workflow import router as internal_memo_order_workflow_router


class UTF8JSONResponse(JSONResponse):
    media_type = "application/json; charset=utf-8"


_docs_url = None if is_prod_env() else "/docs"
_redoc_url = None if is_prod_env() else "/redoc"
_openapi_url = None if is_prod_env() else "/openapi.json"

app = FastAPI(
    title="Corpsite MVP",
    dependencies=[Depends(enforce_documentation_request)],
    default_response_class=UTF8JSONResponse,
    docs_url=_docs_url,
    redoc_url=_redoc_url,
    openapi_url=_openapi_url,
)


# -----------------------
# OpenAPI
# IMPORTANT:
# Не добавляем securitySchemes вручную (BearerAuth удалён).
# FastAPI сам сформирует securitySchemes из Security(HTTPBearer) зависимостей (JWTBearer).
# -----------------------
def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema

    schema = get_openapi(
        title=app.title,
        version="0.1.0",
        description=app.description,
        routes=app.routes,
    )

    app.openapi_schema = schema
    return app.openapi_schema


app.openapi = custom_openapi


_origins = cors_allowed_origins()
if not _origins and not is_prod_env():
    _origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Content-SHA256", "X-Request-ID"],
)

# -----------------------
# Routers (public)
# -----------------------
app.include_router(meta_router)
app.include_router(table_export_router)
app.include_router(auth_router)  # /auth/login, /auth/me
app.include_router(tasks_router)
app.include_router(task_events_router)  # MUST be before legacy /tasks/me/events if any
app.include_router(tg_bind_router)
app.include_router(tg_bot_internal_router)
app.include_router(directory_router)

# Regular tasks — /regular-tasks/scheduler-status lives in regular_tasks_public_router
# and must stay registered before /regular-tasks/{regular_task_id} in that router.
app.include_router(regular_tasks_public_router)
app.include_router(regular_tasks_router)  # /regular-task-runs, /import-xlsx

# ADR-042 Phase B4 — sysadmin API (privileged guard, no enforcement)
app.include_router(admin_router)
app.include_router(openai_integration_admin_router)
app.include_router(manual_batch_delete_router)
# ADR-043 Phase C4.1 — personnel lifecycle API
app.include_router(personnel_admin_router)
app.include_router(personnel_settings_router)
# PMF-3A — personnel migration draft API
app.include_router(personnel_migration_router)
app.include_router(ppr_stage0_cohort_router)
app.include_router(ppr_stage1_general_router)
app.include_router(ppr_stage2_education_router)
app.include_router(ppr_stage3_training_router)
app.include_router(ppr_migration_status_router)
from app.personnel_files.router import router as personnel_files_router
from app.personnel_files.upload_limit import PersonnelFileUploadLimit
app.add_middleware(PersonnelFileUploadLimit)
app.include_router(personnel_files_router)
app.include_router(ppr_router)
app.include_router(personnel_photo_router)
app.include_router(ppr_self_router)
app.include_router(person_card_change_request_router)
app.include_router(relative_change_request_router)
app.include_router(ppr_self_orders_router)
app.include_router(ppr_self_orders_public_router)
app.include_router(ppr_self_applications_router)
app.include_router(ppr_command_router)
app.include_router(ppr_card_command_router)
app.include_router(ppr_general_identity_correction_router)
from app.api.education_program_kinds_router import router as education_program_kinds_router
app.include_router(education_program_kinds_router)
from app.api.education_document_references_router import router as education_document_references_router
app.include_router(education_document_references_router)
app.include_router(personnel_verification_router)
app.include_router(personnel_intake_public_router)
app.include_router(personnel_intake_tenure_router)
app.include_router(operational_orders_router)
app.include_router(incoming_information_router)
app.include_router(internal_memos_router)
app.include_router(internal_memo_resolution_router)
app.include_router(internal_memo_task_router)
app.include_router(internal_memo_task_result_router)
app.include_router(internal_memo_result_router)
app.include_router(internal_memo_review_chain_router)
app.include_router(internal_memo_order_workflow_router)
app.include_router(internal_memo_diagnostics_router)

# -----------------------
# Routers (internal)
# -----------------------
app.include_router(internal_regular_tasks_router)
app.include_router(onboarding_internal_router)


@app.on_event("startup")
def _start_manual_batch_delete_worker() -> None:
    from app.services.manual_batch_delete_service import start_worker
    start_worker()


@app.on_event("shutdown")
def _stop_manual_batch_delete_worker() -> None:
    from app.services.manual_batch_delete_service import stop_worker
    stop_worker()


# -----------------------
# Models (minimal)
# -----------------------
class PeriodCreate(BaseModel):
    date_start: date
    date_end: date
    label: str = Field(..., min_length=1, max_length=50)


class PeriodOut(BaseModel):
    period_id: int
    kind: str
    date_start: date
    date_end: date
    label: str
    is_closed: bool


class GenerateTasksRequest(BaseModel):
    initiator_user_id: int | None = None


def _require_privileged_user(user: Dict[str, Any]) -> None:
    if not is_privileged(user):
        raise HTTPException(status_code=403, detail="Access denied")


# -----------------------
# Health
# -----------------------
@app.get("/health")
def health():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok"}


# -----------------------
# (1) Periods: create/list (MONTH only for MVP)
# -----------------------
@app.post("/periods", response_model=PeriodOut)
def create_period(
    payload: PeriodCreate,
    user: Dict[str, Any] = Depends(get_current_user),
):
    _require_privileged_user(user)

    if payload.date_start > payload.date_end:
        raise HTTPException(status_code=400, detail="date_start must be <= date_end")

    try:
        with engine.begin() as conn:
            row = conn.execute(
                text(
                    """
                    INSERT INTO reporting_periods (kind, date_start, date_end, label)
                    VALUES ('MONTH', :ds, :de, :label)
                    RETURNING period_id, kind, date_start, date_end, label, is_closed
                    """
                ),
                {"ds": payload.date_start, "de": payload.date_end, "label": payload.label},
            ).fetchone()
    except IntegrityError:
        raise_error(
            ErrorCode.PERIODS_CONFLICT_EXISTS,
            extra={
                "kind": "MONTH",
                "date_start": payload.date_start.isoformat(),
                "date_end": payload.date_end.isoformat(),
            },
        )

    return PeriodOut(
        period_id=int(row[0]),
        kind=str(row[1]),
        date_start=row[2],
        date_end=row[3],
        label=str(row[4]),
        is_closed=bool(row[5]),
    )


@app.get("/periods/current")
def get_current_period(user: Dict[str, Any] = Depends(get_current_user)):
    from app.personnel_applications.application.hire_approval_task_service import current_hire_task_period

    with engine.connect() as conn:
        period = current_hire_task_period(conn)
    return {"period_id": int(period["period_id"]) if period else 0,
            "name": str(period["label"] or "") if period else ""}


@app.get("/periods", response_model=List[PeriodOut])
def list_periods(user: Dict[str, Any] = Depends(get_current_user)):
    _require_privileged_user(user)

    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT period_id, kind, date_start, date_end, label, is_closed
                FROM reporting_periods
                WHERE kind = 'MONTH'
                ORDER BY date_start DESC
                """
            )
        ).fetchall()

    return [
        PeriodOut(
            period_id=int(r[0]),
            kind=str(r[1]),
            date_start=r[2],
            date_end=r[3],
            label=str(r[4]),
            is_closed=bool(r[5]),
        )
        for r in rows
    ]


# -----------------------
# (2) Generate monthly tasks for a period
# -----------------------
@app.post("/periods/{period_id}/generate-tasks")
def generate_tasks(
    period_id: int,
    payload: GenerateTasksRequest | None = None,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    _require_privileged_user(user)
    initiator_user_id = int(user["user_id"])

    with engine.begin() as conn:
        existing_before = conn.execute(
            text("SELECT COUNT(1) FROM tasks WHERE period_id = :pid"),
            {"pid": int(period_id)},
        ).scalar() or 0

        row = conn.execute(
            text("SELECT generate_monthly_tasks(:pid, :initiator)"),
            {"pid": int(period_id), "initiator": initiator_user_id},
        ).fetchone()

        created_count = int(row[0]) if row and row[0] is not None else 0

        if int(existing_before) > 0 and created_count == 0:
            raise_error(
                ErrorCode.PERIODS_CONFLICT_TASKS_ALREADY_GENERATED,
                extra={"period_id": int(period_id)},
            )

    return {"period_id": int(period_id), "created_tasks": int(created_count)}
