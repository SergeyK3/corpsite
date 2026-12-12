"""Export published application texts and restore them through the normal editor lifecycle.

The manifest contains template text only. Employee applications and author IDs are
never exported. Restore refuses to replace a different published or draft version.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from sqlalchemy import text

from app.db.engine import engine
from app.services.personnel_application_template_service import (
    FIELDS,
    TYPE_CODES,
    _validate,
    get_template,
    publish_draft,
    save_draft,
)

ROOT = Path(__file__).resolve().parents[2] / "app" / "resources" / "personnel_application_templates"
KEYS = ("schema_version", "type_code", "name_ru", "name_kk", "source_version_number", *FIELDS, "content_sha256")


def _canonical(data: dict) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _digest(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _path(type_code: str, version_number: int) -> Path:
    if type_code not in TYPE_CODES or version_number < 1:
        raise ValueError("Unsupported application template type or version")
    return ROOT / type_code / f"published-v{version_number}.json"


def _load(type_code: str, version_number: int) -> dict:
    path = _path(type_code, version_number)
    raw = path.read_bytes()
    data = json.loads(raw.decode("utf-8"))
    if tuple(data) != KEYS or raw != _canonical(data):
        raise ValueError(f"Noncanonical application template manifest: {path}")
    if data["schema_version"] != 1 or data["type_code"] != type_code or data["source_version_number"] != version_number:
        raise ValueError(f"Wrong application template identity: {path}")
    if data["content_sha256"] != _digest({key: data[key] for key in KEYS if key != "content_sha256"}):
        raise ValueError(f"Application template checksum mismatch: {path}")
    _validate(data, type_code=type_code, publication=True)
    return data


def export_published(type_code: str, version_id: int) -> str:
    if type_code not in TYPE_CODES or version_id < 1:
        raise ValueError("Explicit supported type and positive published version ID required")
    with engine.connect() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        row = conn.execute(text("""
            SELECT t.type_code, t.name_ru, t.name_kk, v.version_number,
                   v.status, v.header_ru, v.header_kk, v.title_ru, v.title_kk,
                   v.body_ru, v.body_kk, v.signature_ru, v.signature_kk
            FROM public.personnel_application_templates t
            JOIN public.personnel_application_template_versions v ON v.template_id=t.template_id
            WHERE t.type_code=:type_code AND v.version_id=:version_id
        """), {"type_code": type_code, "version_id": version_id}).mappings().one_or_none()
    if row is None or row["status"] != "PUBLISHED":
        raise ValueError("The identified application template version is not published")
    data = {"schema_version": 1, "type_code": type_code,
            "name_ru": row["name_ru"], "name_kk": row["name_kk"],
            "source_version_number": row["version_number"],
            **{field: row[field] for field in FIELDS}}
    _validate(data, type_code=type_code, publication=True)
    data["content_sha256"] = _digest(data)
    path = _path(type_code, row["version_number"])
    payload = _canonical(data)
    if path.exists():
        if path.read_bytes() != payload:
            raise ValueError(f"Refusing to replace immutable manifest: {path}")
        return "NO_OP"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return "EXPORTED"


def restore(type_code: str, version_number: int, *, actor_user_id: int | None, apply: bool) -> str:
    manifest = _load(type_code, version_number)
    current = get_template(type_code)
    if (current["name_ru"], current["name_kk"]) != (manifest["name_ru"], manifest["name_kk"]):
        return "IDENTITY_CONFLICT"
    values = {field: manifest[field] for field in FIELDS}
    published, draft = current["published"], current["draft"]
    if published:
        return "NO_OP" if all(published[field] == values[field] for field in FIELDS) else "PUBLISHED_CONFLICT"
    if draft and any(draft[field] != values[field] for field in FIELDS):
        return "DRAFT_CONFLICT"
    if not apply:
        return "READY_TO_PUBLISH" if draft else "READY_TO_CREATE_AND_PUBLISH"
    if actor_user_id is None or actor_user_id < 1:
        raise ValueError("An existing actor user ID is required to publish through the normal lifecycle")
    if draft is None:
        draft = save_draft(type_code, values, actor_user_id,
                           expected_version_id=None, expected_revision=None,
                           expected_published_version_id=None)
    publish_draft(type_code, int(draft["version_id"]), int(draft["revision"]), actor_user_id)
    return "PUBLISHED"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("export", "plan", "restore"))
    parser.add_argument("--type", required=True, dest="type_code")
    parser.add_argument("--version-id", type=int)
    parser.add_argument("--version-number", type=int, default=1)
    parser.add_argument("--actor-user-id", type=int)
    args = parser.parse_args()
    if args.action == "export":
        if args.version_id is None:
            parser.error("--version-id is required for export")
        outcome = export_published(args.type_code, args.version_id)
    else:
        if args.action == "restore" and args.actor_user_id is None:
            parser.error("--actor-user-id is required for restore")
        outcome = restore(args.type_code, args.version_number,
                          actor_user_id=args.actor_user_id, apply=args.action == "restore")
    print(f"{args.type_code}: {outcome}")


if __name__ == "__main__":
    main()
