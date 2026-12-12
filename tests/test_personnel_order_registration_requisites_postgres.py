"""Rollback-only TEST project for atomic personnel-order registration requisites."""
from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.db.engine import engine
from app.services.personnel_order_evidence_scope_service import create_personnel_order_evidence_scope_tx
from app.services.personnel_order_document_header_service import PersonnelOrderDuplicateError
from app.services.personnel_orders_command_service import (
    PersonnelOrderConflictError,
    register_personnel_order_tx,
)
from app.services.personnel_orders_query_service import PersonnelOrderValidationError


def _header(conn, order_id: int) -> dict:
    return dict(conn.execute(text("""
        SELECT order_number, order_date, status, document_revision
        FROM public.personnel_orders WHERE order_id=:id
    """), {"id": order_id}).mappings().one())


def test_registration_requisites_are_atomic_on_separate_test_project():
    assert engine.url.database == "corpsite_hire_accept_20261120_test"
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            actor = int(conn.execute(text("SELECT user_id FROM public.users ORDER BY user_id LIMIT 1")).scalar_one())
            suffix = uuid4().hex[:12]
            date = conn.execute(text("SELECT CURRENT_DATE")).scalar_one()
            target_number = f"ПРОЕКТ-ЗАЯВЛЕНИЕ-TEST-{suffix}"
            duplicate_number = f"TEST-REG-DUP-{suffix}"
            free_number = f"TEST-REG-OK-{suffix}"
            employee_id = int(conn.execute(text("""
                INSERT INTO public.employees(full_name,is_active,operational_status)
                VALUES (:name,TRUE,'active') RETURNING employee_id
            """), {"name": f"Order registration fixture {suffix}"}).scalar_one())
            order_id = int(conn.execute(text("""
                INSERT INTO public.personnel_orders
                    (order_number,order_date,order_type_code,status,source_mode,created_by)
                VALUES (:number,:date,'TRANSFER','READY_FOR_SIGNATURE','DIGITAL',:actor)
                RETURNING order_id
            """), {"number": target_number, "date": date, "actor": actor}).scalar_one())
            create_personnel_order_evidence_scope_tx(conn, order_id=order_id)
            conn.execute(text("""
                INSERT INTO public.personnel_order_items
                    (order_id,item_number,item_type_code,employee_id,effective_date,item_status,payload)
                VALUES (:order,1,'TRANSFER',:employee,:date,'ACTIVE','{}'::jsonb)
            """), {"order": order_id, "employee": employee_id, "date": date})
            other_id = int(conn.execute(text("""
                INSERT INTO public.personnel_orders
                    (order_number,order_date,order_type_code,status,source_mode,created_by)
                VALUES (:number,:date,'TRANSFER','REGISTERED','DIGITAL',:actor)
                RETURNING order_id
            """), {"number": duplicate_number, "date": date, "actor": actor}).scalar_one())
            before, other_before = _header(conn, order_id), _header(conn, other_id)

            with pytest.raises(PersonnelOrderDuplicateError):
                register_personnel_order_tx(
                    conn, order_id=order_id, target_status="REGISTERED",
                    order_number=duplicate_number, order_date=date,
                )
            assert _header(conn, order_id) == before
            assert _header(conn, other_id) == other_before

            another_day = date + timedelta(days=1)
            if another_day.year != date.year:
                another_day = date - timedelta(days=1)
            with pytest.raises(PersonnelOrderConflictError, match="уже занят"):
                register_personnel_order_tx(
                    conn, order_id=order_id, target_status="REGISTERED",
                    order_number=duplicate_number, order_date=another_day,
                )
            assert _header(conn, order_id) == before

            with pytest.raises(PersonnelOrderValidationError, match="технического номера"):
                register_personnel_order_tx(
                    conn, order_id=order_id, target_status="REGISTERED",
                    order_number=target_number, order_date=date,
                )
            assert _header(conn, order_id) == before

            register_personnel_order_tx(
                conn, order_id=order_id, target_status="REGISTERED",
                order_number=free_number, order_date=date,
            )
            after = _header(conn, order_id)
            assert after == {"order_number": free_number, "order_date": date,
                             "status": "REGISTERED",
                             "document_revision": before["document_revision"] + 1}
            assert _header(conn, other_id) == other_before
            with pytest.raises(PersonnelOrderConflictError, match="нельзя зарегистрировать"):
                register_personnel_order_tx(
                    conn, order_id=order_id, target_status="REGISTERED",
                    order_number=f"TEST-REG-SECOND-{suffix}", order_date=date,
                )
            assert _header(conn, order_id) == after
        finally:
            transaction.rollback()
