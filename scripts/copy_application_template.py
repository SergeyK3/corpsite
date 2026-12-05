#!/usr/bin/env python3
"""Create a TEST application-template draft through the same admin API as the UI.

CORPSITE_TEST_ADMIN_TOKEN=<admin JWT> python scripts/copy_application_template.py 4 \
  --name-ru 'Новая копия' --name-kk 'Жаңа көшірме' --dry-run

Only TEST and its loopback backend port are accepted. The script never publishes.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

FIELDS = ("header_ru", "header_kk", "title_ru", "title_kk", "body_ru", "body_kk", "signature_ru", "signature_kk")
DEFAULT_URL = "https://test.mmc.004.kz/api"


class CopyError(RuntimeError):
    pass


def request_json(base_url: str, token: str, path: str, *, body: dict | None = None) -> dict | list:
    url = base_url.rstrip("/") + path
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    request = Request(url, data=data, method="POST" if body is not None else "GET",
                      headers={"Authorization": "Bearer " + token,
                               **({"Content-Type": "application/json"} if data is not None else {})})
    try:
        with urlopen(request, timeout=20) as response:
            return json.load(response)
    except HTTPError as exc:
        try:
            detail = json.load(exc).get("detail")
            message = detail.get("message") if isinstance(detail, dict) else None
        except (ValueError, AttributeError):
            message = None
        raise CopyError(f"Сервер TEST вернул {exc.code}: {message or exc.reason}") from exc
    except URLError as exc:
        raise CopyError(f"TEST недоступен: {exc.reason}") from exc


def checked_base_url(value: str) -> str:
    parsed = urlparse(value.rstrip("/"))
    if parsed.scheme == "https" and parsed.hostname == "test.mmc.004.kz" and parsed.port in (None, 443) and parsed.path in ("", "/api"):
        return value.rstrip("/")
    if parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost") and parsed.port == 8003 and parsed.path == "":
        return value.rstrip("/")
    raise CopyError("Разрешён только TEST: https://test.mmc.004.kz/api или http://127.0.0.1:8003.")


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(description="Создать черновик шаблона заявления на основе версии через API TEST.")
    command.add_argument("source_version_id", type=int, help="ID исходной сохранённой версии")
    command.add_argument("--name-ru", required=True, help="Новое название RU")
    command.add_argument("--name-kk", required=True, help="Новое название KK")
    command.add_argument("--target-type", help="Вид заявления; по умолчанию как у источника")
    command.add_argument("--base-url", default=DEFAULT_URL, help="Адрес API TEST")
    command.add_argument("--edits-json", type=Path, help="JSON-объект с необязательными правками восьми текстовых полей")
    for field in FIELDS:
        command.add_argument("--" + field.replace("_", "-"), help=f"Новый текст {field}")
    command.add_argument("--dry-run", action="store_true", help="Проверить права, версию, имя и поля без записи")
    return command


def run(args: argparse.Namespace) -> dict:
    base = checked_base_url(args.base_url)
    token = os.environ.get("CORPSITE_TEST_ADMIN_TOKEN", "").strip()
    if not token:
        raise CopyError("Задайте CORPSITE_TEST_ADMIN_TOKEN для штатной авторизации администратора TEST.")
    if args.source_version_id < 1:
        raise CopyError("ID исходной версии должен быть положительным.")
    source = request_json(base, token, f"/admin/application-template-variants/versions/{args.source_version_id}")
    assert isinstance(source, dict)
    target_type = args.target_type or source["type_code"]
    values = {field: source[field] for field in FIELDS}
    if args.edits_json:
        edits = json.loads(args.edits_json.read_text(encoding="utf-8"))
        if not isinstance(edits, dict) or set(edits) - set(FIELDS) or any(not isinstance(value, str) for value in edits.values()):
            raise CopyError("--edits-json допускает только текстовые поля шапки, заголовка, тела и подписи RU/KK.")
        values.update(edits)
    for field in FIELDS:
        changed = getattr(args, field)
        if changed is not None:
            values[field] = changed
    name_ru, name_kk = args.name_ru.strip(), args.name_kk.strip()
    if not name_ru or not name_kk:
        raise CopyError("Укажите непустые названия RU и KK.")

    catalog = request_json(base, token, "/admin/application-templates")
    assert isinstance(catalog, list)
    for item in catalog:
        if item["type_code"] != target_type:
            continue
        ru_match = item["name_ru"].strip().casefold() == name_ru.casefold()
        kk_match = item["name_kk"].strip().casefold() == name_kk.casefold()
        if not (ru_match or kk_match):
            continue
        state = request_json(base, token, f"/admin/application-template-variants/{item['template_id']}")
        assert isinstance(state, dict)
        version = state.get("draft") or state.get("published")
        if ru_match and kk_match and version and version.get("copied_from_version_id") == args.source_version_id and all(version[field] == values[field] for field in FIELDS):
            return {"template_id": item["template_id"], "draft_version_id": version["version_id"],
                    "source_version_id": args.source_version_id, "status": version["status"], "already_exists": True,
                    "publication_issues": state.get("publication_issues", [])}
        raise CopyError(f"Название уже занято шаблоном ID {item['template_id']}; повторное создание остановлено.")

    body = {**values, "source_version_id": args.source_version_id,
            "expected_revision": source["revision"], "target_type_code": target_type,
            "name_ru": name_ru, "name_kk": name_kk}
    path = "/admin/application-template-variants/copies" + ("?dry_run=true" if args.dry_run else "")
    result = request_json(base, token, path, body=body)
    assert isinstance(result, dict)
    if args.dry_run:
        return {"dry_run": True, "source_version_id": args.source_version_id,
                "target_type_code": target_type, "would_create": result["would_create"],
                "publication_issues": result["publication_issues"]}
    return {"template_id": result["template_id"], "draft_version_id": result["draft"]["version_id"],
            "source_version_id": args.source_version_id, "status": result["draft"]["status"],
            "publication_issues": result["publication_issues"]}


def main() -> int:
    args = parser().parse_args()
    try:
        print(json.dumps(run(args), ensure_ascii=False))
    except (CopyError, ValueError, KeyError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
