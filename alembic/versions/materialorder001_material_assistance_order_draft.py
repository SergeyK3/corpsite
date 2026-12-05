"""Allow material-assistance personnel order drafts on TEST."""
from alembic import op

revision = "materialorder001"
down_revision = "apptpl006"
branch_labels = None
depends_on = None

_COMMON = (
    "HIRE", "TRANSFER", "TERMINATION", "CONCURRENT_DUTY_START",
    "CONCURRENT_DUTY_END", "LEAVE.ANNUAL.RECALL", "LEAVE.ANNUAL.GRANT",
    "LEAVE.UNPAID.GRANT", "SUPPLEMENTARY_PAY", "RETURN_FROM_CHILDCARE_LEAVE",
    "LEAVE.CHILDCARE.GRANT", "QUALIFICATION_CATEGORY", "SERVICE_LENGTH_CHANGE",
    "EDUCATION_INFORMATION_CHANGE", "PERSONAL_DATA_CHANGE",
)


def _replace(include_material: bool) -> None:
    types = _COMMON + (("MATERIAL_ASSISTANCE",) if include_material else ())
    for table, column, constraint, extra in (
        ("personnel_orders", "order_type_code", "chk_personnel_orders_order_type_code", ("COMPOSITE",)),
        ("personnel_order_items", "item_type_code", "chk_personnel_order_items_item_type_code", ()),
    ):
        allowed = ", ".join("'" + value + "'" for value in types + extra)
        op.execute(f"ALTER TABLE public.{table} DROP CONSTRAINT {constraint}")
        op.execute(f"ALTER TABLE public.{table} ADD CONSTRAINT {constraint} CHECK ({column} IN ({allowed}))")


def upgrade() -> None:
    _replace(True)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.personnel_orders
                     WHERE order_type_code='MATERIAL_ASSISTANCE')
             OR EXISTS (SELECT 1 FROM public.personnel_order_items
                        WHERE item_type_code='MATERIAL_ASSISTANCE') THEN
            RAISE EXCEPTION 'Material assistance orders exist; downgrade would reject them';
          END IF;
        END $$;
    """)
    _replace(False)
