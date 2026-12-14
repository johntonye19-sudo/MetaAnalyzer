from datetime import datetime
from typing import Any

from pydantic import BaseModel


class AuditEventResponse(BaseModel):
    id: int
    investigation_id: int
    evidence_id: int | None
    actor_user_id: int | None
    event_type: str
    event_data: dict[str, Any]
    previous_hash: str | None
    event_hash: str
    created_at: datetime

    model_config = {"from_attributes": True}


class AuditVerificationResponse(BaseModel):
    is_valid: bool
    event_count: int
    first_invalid_event_id: int | None
