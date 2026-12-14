from datetime import datetime
from typing import Any

from pydantic import BaseModel


class EvidenceResponse(BaseModel):
    id: int
    investigation_id: int
    uploaded_by_id: int
    original_filename: str
    media_type: str
    size_bytes: int
    sha256: str
    analysis_status: str
    extracted_metadata: dict[str, Any] | None
    analysis_error: str | None
    created_at: datetime

    model_config = {"from_attributes": True}
