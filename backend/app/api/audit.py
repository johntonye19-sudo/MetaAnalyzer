from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.investigations import authorized_investigation
from app.core.database import get_db
from app.investigations.audit import InvestigationAuditEvent, verify_event_chain
from app.investigations.audit_schemas import AuditEventResponse, AuditVerificationResponse
from app.investigations.entities import Investigation

router = APIRouter(prefix="/api/investigations", tags=["audit trail"])


@router.get("/{investigation_id}/audit-events", response_model=list[AuditEventResponse])
async def list_audit_events(
    investigation: Investigation = Depends(authorized_investigation),
    db: AsyncSession = Depends(get_db),
) -> list[InvestigationAuditEvent]:
    result = await db.execute(
        select(InvestigationAuditEvent)
        .where(InvestigationAuditEvent.investigation_id == investigation.id)
        .order_by(InvestigationAuditEvent.id)
    )
    return list(result.scalars().all())


@router.get("/{investigation_id}/audit-events/verify", response_model=AuditVerificationResponse)
async def verify_audit_events(
    investigation: Investigation = Depends(authorized_investigation),
    db: AsyncSession = Depends(get_db),
) -> AuditVerificationResponse:
    result = await db.execute(
        select(InvestigationAuditEvent)
        .where(InvestigationAuditEvent.investigation_id == investigation.id)
        .order_by(InvestigationAuditEvent.id)
    )
    events = list(result.scalars().all())
    first_invalid_event_id = verify_event_chain(events)
    return AuditVerificationResponse(
        is_valid=first_invalid_event_id is None,
        event_count=len(events),
        first_invalid_event_id=first_invalid_event_id,
    )
