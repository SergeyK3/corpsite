from contextlib import contextmanager

import pytest
from fastapi import FastAPI, HTTPException
from pydantic import ValidationError
from starlette.testclient import TestClient

from app.auth import get_current_user
from app.directory import personnel_demo_routes as routes
from app.directory.personnel_demo_routes import CabinetDocumentMonthIn
from app.services import cabinet_document_month_service as service


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Connection:
    def __init__(self, values):
        self.values = values

    def execute(self, statement, params):
        sql = str(statement)
        key = (params["user_id"], params["unit_id"])
        if sql.lstrip().startswith("SELECT"):
            return _Result(self.values.get(key))
        assert "cabinet_document_month_preferences" in sql
        self.values[key] = params["month_start"].strftime("%Y-%m")
        return _Result(None)


class _Engine:
    def __init__(self):
        self.values = {}

    @contextmanager
    def connect(self):
        yield _Connection(self.values)

    begin = connect


def test_document_month_is_scoped_to_user_and_department(monkeypatch):
    engine = _Engine()
    monkeypatch.setattr(service, "engine", engine)
    monkeypatch.setattr(service, "_binding", lambda _conn, user: (
        user["unit_id"], "Department", user["user_id"]))

    first = {"user_id": 17, "unit_id": 30}
    other_user = {"user_id": 18, "unit_id": 30}
    other_unit = {"user_id": 17, "unit_id": 31}
    assert service.get_document_month(first) == {"unit_id": 30, "month": None}
    assert service.set_document_month(first, "2026-08")["month"] == "2026-08"
    assert service.get_document_month(first)["month"] == "2026-08"
    assert service.get_document_month(other_user)["month"] is None
    assert service.get_document_month(other_unit)["month"] is None
    service.set_document_month(other_unit, "2026-09")
    assert service.get_document_month(first)["month"] == "2026-08"
    assert service.get_document_month(other_unit)["month"] == "2026-09"


def test_invalid_month_and_denied_access_never_write(monkeypatch):
    engine = _Engine()
    monkeypatch.setattr(service, "engine", engine)
    monkeypatch.setattr(service, "_binding", lambda _conn, _user: (_ for _ in ()).throw(HTTPException(403)))

    with pytest.raises(ValidationError):
        CabinetDocumentMonthIn(month="2026-13")
    with pytest.raises(HTTPException) as invalid:
        service.set_document_month({"user_id": 17}, "2026-13")
    assert invalid.value.status_code == 422
    with pytest.raises(HTTPException) as forbidden:
        service.set_document_month({"user_id": 17}, "2026-08")
    assert forbidden.value.status_code == 403
    assert engine.values == {}


def test_month_endpoint_validates_before_service_and_disables_cache(monkeypatch):
    app = FastAPI()
    app.include_router(routes.router, prefix="/directory")
    app.dependency_overrides[get_current_user] = lambda: {"user_id": 17, "unit_id": 30}
    written = []
    monkeypatch.setattr(routes, "get_document_month", lambda _user: {"unit_id": 30, "month": None})
    monkeypatch.setattr(routes, "set_document_month", lambda _user, month: (
        written.append(month) or {"unit_id": 30, "month": month}))
    client = TestClient(app)

    first = client.get("/directory/cabinet-document-month")
    assert first.json() == {"unit_id": 30, "month": None}
    assert first.headers["cache-control"] == "no-store"
    assert client.put("/directory/cabinet-document-month", json={"month": "2026-13"}).status_code == 422
    assert written == []
    selected = client.put("/directory/cabinet-document-month", json={"month": "2026-08"})
    assert selected.json() == {"unit_id": 30, "month": "2026-08"}
    assert selected.headers["cache-control"] == "no-store"
    assert written == ["2026-08"]
