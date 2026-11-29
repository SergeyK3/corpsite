"""Route-level authorization for the shared test-data cleanup planner."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security.admin_guard import require_sysadmin_api
from app.api.test_data_cleanup_routes import cleanup


@pytest.fixture
def client():
    yield TestClient(app)
    app.dependency_overrides.pop(require_sysadmin_api, None)


@pytest.mark.parametrize("context", [
    {"user_id": 1, "role_id": 3},
    {"user_id": 1, "role_id": 4},
    {"user_id": 1, "role_id": 2, "is_sysadmin_assistant": True},
])
def test_non_sysadmin_cannot_preview_or_delete(client, monkeypatch, context):
    app.dependency_overrides[require_sysadmin_api] = lambda: context
    called = []
    monkeypatch.setattr(cleanup, "preview", lambda *_: called.append("preview"))
    monkeypatch.setattr(cleanup, "delete", lambda **_: called.append("delete"))
    assert client.post("/admin/test-data-cleanup/task/preview", json={"object_ids": [42]}).status_code == 403
    assert client.post("/admin/test-data-cleanup/task/delete", json={
        "object_ids": [42], "snapshot_hash": "a" * 64, "confirmed": True,
    }).status_code == 403
    assert called == []


def test_sysadmin_preview_uses_server_planner(client, monkeypatch):
    app.dependency_overrides[require_sysadmin_api] = lambda: {
        "user_id": 7, "role_id": 2, "is_sysadmin_assistant": False,
    }
    called = []
    def fake_preview(kind, ids, evidence):
        called.append((kind, ids, evidence))
        return {"kind": kind, "items": [], "can_delete": False, "snapshot_hash": "b" * 64}
    monkeypatch.setattr(cleanup, "preview", fake_preview)
    response = client.post("/admin/test-data-cleanup/task/preview", json={
        "object_ids": [42], "evidence": {"42": "Synthetic fixture provenance"},
    })
    assert response.status_code == 200
    assert called == [("task", [42], {"42": "Synthetic fixture provenance"})]
