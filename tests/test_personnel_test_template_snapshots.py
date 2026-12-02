"""Repository snapshots must remain complete and tamper-evident without a DB."""
from pathlib import Path

import pytest

from app.scripts import personnel_application_template_manifest as application
from app.scripts import personnel_order_variant_manifest as variant
from app.services.personnel_order_template_manifest import load_manifest


@pytest.mark.parametrize("type_code", ["LEAVE.ANNUAL.GRANT", "LEAVE.UNPAID.REQUEST", "TRANSFER.REQUEST"])
def test_published_application_snapshot_has_valid_ru_kk_texts(type_code):
    manifest = application._load(type_code, 1)
    assert manifest["name_ru"] and manifest["name_kk"]
    assert manifest["body_ru"] and manifest["body_kk"]
    assert not any("employee_id" in key or "user_id" in key for key in manifest)


def test_published_nondefault_order_variant_keeps_identity_and_bilingual_texts():
    manifest = variant.load("QUALIFICATION_CATEGORY", 1, 2)
    assert manifest["name_ru"] and manifest["name_kk"]
    assert manifest["body_template_ru"] and manifest["body_template_kk"]
    assert not any("employee_id" in key or "user_id" in key for key in manifest)


@pytest.mark.parametrize("type_code", ["HIRE", "LEAVE.ANNUAL.GRANT"])
def test_published_default_order_snapshots_use_standard_manifest(type_code):
    path = Path(__file__).resolve().parents[1] / "app" / "resources" / "personnel_order_templates" / type_code / "draft-v1.json"
    manifest = load_manifest(path)
    assert manifest["body_template_ru"] and manifest["body_template_kk"]


def test_application_snapshot_rejects_modified_ru_text(tmp_path, monkeypatch):
    source = application._path("TRANSFER.REQUEST", 1)
    target = tmp_path / "TRANSFER.REQUEST" / "published-v1.json"
    target.parent.mkdir()
    target.write_bytes(source.read_bytes().replace(b"transfer_date", b"change_date"))
    monkeypatch.setattr(application, "ROOT", tmp_path)
    with pytest.raises(ValueError):
        application._load("TRANSFER.REQUEST", 1)
