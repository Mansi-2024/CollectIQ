from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.messaging.channels import get_email_sms_status
from app.models.agent_recovery import MarketingLead

router = APIRouter(prefix="/public", tags=["public"])


class ContactLeadRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    business_name: str = Field(min_length=2, max_length=200)
    work_email: EmailStr
    phone: str | None = Field(default=None, max_length=32)
    business_category: str = Field(default="msme", max_length=80)
    message: str = Field(min_length=5, max_length=2000)
    consent_given: bool


@router.post("/contact", status_code=status.HTTP_201_CREATED)
def submit_contact_lead(
    payload: ContactLeadRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    email_status = get_email_sms_status()["email"]["configured"]
    lead = MarketingLead(
        name=payload.name.strip(),
        business_name=payload.business_name.strip(),
        work_email=str(payload.work_email).lower(),
        phone=payload.phone.strip() if payload.phone else None,
        business_category=payload.business_category,
        message=payload.message.strip(),
        consent_given=payload.consent_given,
        email_notification_sent=False,
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return {
        "id": str(lead.id),
        "saved": True,
        "email_notification_sent": False,
        "message": (
            "Your enquiry has been saved securely. "
            + (
                "No outbound email notification was sent because email delivery is not configured "
                "in this environment."
                if not email_status
                else "Our team will review your request shortly."
            )
        ),
    }
