"""Preserve nondefault published personnel order variants without employee data."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from sqlalchemy import text

from app.db.engine import engine
from app.services.personnel_order_template_draft_service import (
    VERSION_FIELDS, _validate, copy_template, get_draft, get_published,
    list_templates, publish_draft, save_draft,
)

ROOT = Path(__file__).resolve().parents[2] / 'app' / 'resources' / 'personnel_order_template_variants'
FIELDS = ('schema_version', 'item_type_code', 'source_template_id', 'source_version_number',
          'name_ru', 'name_kk', 'based_on_built_in', *VERSION_FIELDS, 'content_sha256')


def _bytes(data: dict) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def _hash(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()


def _path(item_type_code: str, source_template_id: int, version_number: int) -> Path:
    if source_template_id < 1 or version_number < 1:
        raise ValueError('Positive template ID and version required')
    return ROOT / item_type_code / f'template-{source_template_id}-published-v{version_number}.json'


def load(item_type_code: str, source_template_id: int, version_number: int) -> dict:
    path = _path(item_type_code, source_template_id, version_number)
    raw = path.read_bytes()
    data = json.loads(raw.decode('utf-8'))
    if tuple(data) != FIELDS or raw != _bytes(data):
        raise ValueError(f'Noncanonical order variant manifest: {path}')
    if (data['schema_version'], data['item_type_code'], data['source_template_id'], data['source_version_number']) != (1, item_type_code, source_template_id, version_number):
        raise ValueError(f'Wrong order variant identity: {path}')
    if data['content_sha256'] != _hash({key: data[key] for key in FIELDS if key != 'content_sha256'}):
        raise ValueError(f'Order variant checksum mismatch: {path}')
    _validate({field: data[field] for field in VERSION_FIELDS}, item_type_code)
    return data


def export_published(item_type_code: str, template_version_id: int) -> str:
    with engine.connect() as conn:
        conn.execute(text('SET TRANSACTION READ ONLY'))
        row = conn.execute(text('''
            SELECT t.template_id AS source_template_id, t.item_type_code, t.name_ru,
                   t.name_kk, t.is_default, v.*
            FROM public.personnel_order_templates t
            JOIN public.personnel_order_template_versions v ON v.template_id=t.template_id
            WHERE v.template_version_id=:version_id AND t.item_type_code=:type_code
        '''), {'version_id': template_version_id, 'type_code': item_type_code}).mappings().one_or_none()
    if row is None or row['status'] != 'PUBLISHED' or row['is_default']:
        raise ValueError('The identified version must be a published nondefault variant')
    data = {'schema_version': 1, 'item_type_code': item_type_code,
            'source_template_id': row['source_template_id'],
            'source_version_number': row['version_number'],
            'name_ru': row['name_ru'], 'name_kk': row['name_kk'],
            'based_on_built_in': row['based_on_built_in'],
            **{field: row[field] for field in VERSION_FIELDS}}
    _validate({field: data[field] for field in VERSION_FIELDS}, item_type_code)
    data['content_sha256'] = _hash(data)
    path = _path(item_type_code, row['source_template_id'], row['version_number'])
    payload = _bytes(data)
    if path.exists():
        if path.read_bytes() != payload:
            raise ValueError(f'Refusing to replace immutable manifest: {path}')
        return 'NO_OP'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return 'EXPORTED'


def restore(item_type_code: str, source_template_id: int, version_number: int, *, actor_user_id: int | None, apply: bool) -> str:
    data = load(item_type_code, source_template_id, version_number)
    values = {field: data[field] for field in VERSION_FIELDS}
    matches = [row for row in list_templates(item_type_code)
               if not row['is_default'] and row['name_ru'] == data['name_ru'] and row['name_kk'] == data['name_kk']]
    if len(matches) > 1:
        return 'IDENTITY_CONFLICT'
    template_id = int(matches[0]['template_id']) if matches else None
    if template_id is not None:
        published = get_published(item_type_code, template_id)
        if published is not None:
            return 'NO_OP' if all(published[field] == values[field] for field in VERSION_FIELDS) else 'PUBLISHED_CONFLICT'
        draft = get_draft(item_type_code, template_id)
        if draft is None or any(draft[field] != values[field] for field in VERSION_FIELDS):
            return 'DRAFT_CONFLICT'
        if not apply:
            return 'READY_TO_PUBLISH'
    elif not apply:
        return 'READY_TO_CREATE_AND_PUBLISH'
    if actor_user_id is None or actor_user_id < 1:
        raise ValueError('An existing actor user ID is required for publication')
    if template_id is None:
        draft = copy_template(item_type_code, None, data['name_ru'], data['name_kk'],
                              actor_user_id, None, base_source='INITIAL')
        template_id = int(draft['template_id'])
        if any(draft[field] != values[field] for field in VERSION_FIELDS):
            draft = save_draft(item_type_code, int(draft['revision']), values,
                               actor_user_id, template_id,
                               expected_template_version_id=int(draft['template_version_id']))
    publish_draft(item_type_code, int(draft['revision']), actor_user_id, template_id)
    return 'PUBLISHED'


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('export', 'plan', 'restore'))
    parser.add_argument('--type', required=True, dest='item_type_code')
    parser.add_argument('--template-version-id', type=int)
    parser.add_argument('--source-template-id', type=int)
    parser.add_argument('--version-number', type=int, default=1)
    parser.add_argument('--actor-user-id', type=int)
    args = parser.parse_args()
    if args.action == 'export':
        if args.template_version_id is None:
            parser.error('--template-version-id is required for export')
        result = export_published(args.item_type_code, args.template_version_id)
    else:
        if args.source_template_id is None:
            parser.error('--source-template-id is required for plan or restore')
        if args.action == 'restore' and args.actor_user_id is None:
            parser.error('--actor-user-id is required for restore')
        result = restore(args.item_type_code, args.source_template_id, args.version_number,
                         actor_user_id=args.actor_user_id, apply=args.action == 'restore')
    print(f'{args.item_type_code}: {result}')


if __name__ == '__main__':
    main()
