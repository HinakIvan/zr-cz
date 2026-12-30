from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class Entrepreneur:
    ico: str
    subject_type: str = "individual"
    first_name: str | None = None
    last_name: str | None = None
    business_name: str | None = None
    rzp_id: str | None = None
    street: str | None = None
    house_number: str | None = None
    city: str | None = None
    postal_code: str | None = None
    region: str | None = None
    activity_name: str = "Projektová činnost ve výstavbě"
    activity_code: str | None = None
    activity_active: bool | None = None
    registration_status: str | None = None
    source: str = "RZP"
    source_url: str | None = None
    last_checked: str | None = None
    raw_metadata: dict[str, Any] | None = None


@dataclass(slots=True)
class Contact:
    ico: str
    contact_type: str
    value: str
    source_url: str
    confidence: float = 0.5
    retrieved_at: str | None = None
