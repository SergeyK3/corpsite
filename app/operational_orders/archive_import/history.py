"""Import historical archive facts without creating live workflow events."""
from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.operational_orders.archive_import.persistence import ArchiveImportPersistenceError


@dataclass(frozen=True)
class ArchiveHistoryCounts:
    orders: int
    links: int
    acknowledgements: int
    controls: int


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def persist_archive_history(
    connection: Connection, *, batch_id: int, orders_workbook: str | Path, mapping_csv: str | Path
) -> ArchiveHistoryCounts:
    workbook_path, mapping_path = Path(orders_workbook), Path(mapping_csv)
    orders_sha, mapping_sha = _sha256(workbook_path), _sha256(mapping_path)
    batch = connection.execute(text("""
        SELECT source_orders_sha256, source_mapping_sha256
        FROM public.operational_order_import_batches WHERE id=:batch_id FOR UPDATE
    """), {"batch_id": batch_id}).mappings().one()
    if batch["source_orders_sha256"] is not None and (batch["source_orders_sha256"], batch["source_mapping_sha256"]) != (orders_sha, mapping_sha):
        raise ArchiveImportPersistenceError("Archive source workbook or mapping changed for an existing batch")

    book = load_workbook(workbook_path, read_only=True, data_only=True)
    try:
        orders = list(book["Приказы"].values)[1:]
        source_links = list(book["Приказ_Подразделение"].values)[1:]
        acknowledgements = list(book["Ознакомление"].values)[1:]
        controls = list(book["Контроль"].values)[1:]
    finally:
        book.close()
    if (len(orders), len(source_links), len(acknowledgements), len(controls)) != (190, 203, 1138, 174):
        raise ArchiveImportPersistenceError("Unexpected agreed archive workbook counts")
    by_order = {int(row[0]): row for row in orders}
    if len(by_order) != 190:
        raise ArchiveImportPersistenceError("Duplicate Excel order ID")
    imported = connection.execute(text("""
        SELECT id, source_file_id, source_excel_order_id
        FROM public.operational_order_import_rows WHERE batch_id=:batch_id
    """), {"batch_id": batch_id}).mappings().all()
    by_pair = {(int(row["source_file_id"]), int(row["source_excel_order_id"])): int(row["id"]) for row in imported if row["source_file_id"] is not None and row["source_excel_order_id"] is not None}
    if len(imported) != 190 or len(by_pair) != 190 or any((int(row[23]), int(row[0])) not in by_pair for row in orders):
        raise ArchiveImportPersistenceError("Imported source identities do not match the orders workbook")

    with mapping_path.open(encoding="utf-8-sig", newline="") as source:
        mapping = {row["код Excel"]: row for row in csv.DictReader(source)}
    if len(mapping) != 39 or any(code not in mapping for code in {row[2] for row in source_links}):
        raise ArchiveImportPersistenceError("Incomplete agreed department mapping")
    units = {}
    for code, row in mapping.items():
        system_code = str(row["code"] or "").strip()
        if not system_code:
            if code not in {"D12", "D13"}:
                raise ArchiveImportPersistenceError(f"Unexpected unbound department {code}")
            units[code] = None
            continue
        found = connection.execute(text("SELECT unit_id, name FROM public.org_units WHERE code=:code AND is_active"), {"code": system_code}).mappings().first()
        if found is None:
            raise ArchiveImportPersistenceError(f"Active org unit {system_code} is missing")
        units[code] = (int(found["unit_id"]), str(found["name"]))

    links = []
    seen_units = set()
    for row in source_links:
        order_id, code = int(row[0]), str(row[2])
        order = by_order[order_id]
        import_row_id = by_pair[(int(order[23]), order_id)]
        unit = units[code]
        unit_id = unit[0] if unit else None
        if unit_id is not None:
            pair = (import_row_id, unit_id)
            if pair in seen_units:
                raise ArchiveImportPersistenceError("Multiple archive codes resolve to one unit for an order")
            seen_units.add(pair)
        archive_name = str(row[3] or "")
        comment = (f"Исходное архивное название: {archive_name}" if unit is None or archive_name != unit[1] else None)
        links.append({"row_id": import_row_id, "code": code, "name": archive_name, "unit_id": unit_id, "origin": "EXCEL", "comment": comment})
    ther_id = units["D22"][0]
    for order_id in (50, 156):
        order = by_order[order_id]
        import_row_id = by_pair[(int(order[23]), order_id)]
        if (import_row_id, ther_id) not in seen_units:
            links.append({"row_id": import_row_id, "code": "D22", "name": "Терапия и паллиативная помощь", "unit_id": ther_id, "origin": "CUSTOMER_DECISION", "comment": "Дополнительная привязка THER по решению заказчика"})
            seen_units.add((import_row_id, ther_id))
    if len(links) != 205:
        raise ArchiveImportPersistenceError("Agreed archive unit link count differs from 205")

    ack_rows = []
    for row in acknowledgements:
        order_id = int(row[1]);order = by_order[order_id]
        ack_rows.append({"row_id": by_pair[(int(order[23]), order_id)], "source_id": int(row[0]), "person": row[3], "position": row[4], "role": row[5], "fact": row[6], "date": row[7], "source": row[8], "code": row[9], "review": row[10], "note": row[11]})
    control_rows = []
    for row in controls:
        order_id = int(row[1]);order = by_order[order_id]
        control_rows.append({"row_id": by_pair[(int(order[23]), order_id)], "source_id": int(row[0]), "position": row[3], "person": row[4], "period": row[5], "due": row[6], "form": row[7], "checked": row[8], "result": row[9], "note": row[10]})

    connection.execute(text("""
        INSERT INTO public.operational_order_archive_unit_links
          (import_row_id, archive_code, archive_name, unit_id, origin, comment)
        VALUES (:row_id, :code, :name, :unit_id, :origin, :comment)
        ON CONFLICT (import_row_id, archive_code) DO NOTHING
    """), links)
    connection.execute(text("""
        INSERT INTO public.operational_order_archive_acknowledgements
          (import_row_id, source_record_id, person_name, position_name, role_name,
           fact_text, acknowledged_on, source_text, archive_code, needs_review, note)
        VALUES (:row_id, :source_id, :person, :position, :role,
                :fact, :date, :source, :code, :review, :note)
        ON CONFLICT (import_row_id, source_record_id) DO NOTHING
    """), ack_rows)
    connection.execute(text("""
        INSERT INTO public.operational_order_archive_controls
          (import_row_id, source_record_id, controller_position, controller_name,
           periodicity_text, next_due_on, reporting_form, last_checked_on,
           last_result, note)
        VALUES (:row_id, :source_id, :position, :person, :period, :due,
                :form, :checked, :result, :note)
        ON CONFLICT (import_row_id, source_record_id) DO NOTHING
    """), control_rows)
    connection.execute(text("""
        UPDATE public.operational_order_import_batches
        SET source_orders_sha256=:orders_sha, source_mapping_sha256=:mapping_sha
        WHERE id=:batch_id
          AND (source_orders_sha256 IS NULL OR
               (source_orders_sha256=:orders_sha AND source_mapping_sha256=:mapping_sha))
    """), {"batch_id": batch_id, "orders_sha": orders_sha, "mapping_sha": mapping_sha})
    counts = ArchiveHistoryCounts(
        orders=190,
        links=connection.execute(text("SELECT count(*) FROM public.operational_order_archive_unit_links l JOIN public.operational_order_import_rows r ON r.id=l.import_row_id WHERE r.batch_id=:batch_id"), {"batch_id": batch_id}).scalar_one(),
        acknowledgements=connection.execute(text("SELECT count(*) FROM public.operational_order_archive_acknowledgements a JOIN public.operational_order_import_rows r ON r.id=a.import_row_id WHERE r.batch_id=:batch_id"), {"batch_id": batch_id}).scalar_one(),
        controls=connection.execute(text("SELECT count(*) FROM public.operational_order_archive_controls c JOIN public.operational_order_import_rows r ON r.id=c.import_row_id WHERE r.batch_id=:batch_id"), {"batch_id": batch_id}).scalar_one(),
    )
    if (counts.links, counts.acknowledgements, counts.controls) != (205, 1138, 174):
        raise ArchiveImportPersistenceError("Archive history counts differ from the agreed package")
    return counts
