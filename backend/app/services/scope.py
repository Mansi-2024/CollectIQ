from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.receivables import Customer, Invoice


def check_scope(
    db: Session, organization_id: UUID, customer_id: UUID | None, invoice_id: UUID | None = None
) -> None:
    if (
        customer_id is not None
        and db.scalar(
            select(Customer.id).where(
                Customer.organization_id == organization_id, Customer.id == customer_id
            )
        )
        is None
    ):
        raise NotFoundError("Customer not found.")
    if invoice_id is not None and (
        customer_id is None
        or db.scalar(
            select(Invoice.id).where(
                Invoice.organization_id == organization_id,
                Invoice.customer_id == customer_id,
                Invoice.id == invoice_id,
            )
        )
        is None
    ):
        raise NotFoundError("Invoice not found for this customer.")
