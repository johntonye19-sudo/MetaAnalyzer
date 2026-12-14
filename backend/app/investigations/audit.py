import hashlib
import hmac
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, JSON, String, event, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base
from app.investigations.entities import Investigation


class InvestigationAuditEvent(Base):
    __tablename__ = "investigation_audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    investigation_id: Mapped[int] = mapped_column(
        ForeignKey("investigations.id", ondelete="RESTRICT"), nullable=False
    )
    evidence_id: Mapped[int | None] = mapped_column(
        ForeignKey("evidence.id", ondelete="RESTRICT"), nullable=True
    )
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    event_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    previous_hash: Mapped[str | None] = mapped_column(String(64))
    event_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


Index(
    "ix_investigation_audit_events_investigation_id_id",
    InvestigationAuditEvent.investigation_id,
    InvestigationAuditEvent.id,
)
Index("ix_investigation_audit_events_evidence_id", InvestigationAuditEvent.evidence_id)


@event.listens_for(InvestigationAuditEvent, "before_update")
@event.listens_for(InvestigationAuditEvent, "before_delete")
def reject_audit_event_mutation(*_: Any) -> None:
    raise ValueError("Investigation audit events are append-only")


def _normalized_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _calculate_event_hash(
    *,
    investigation_id: int,
    evidence_id: int | None,
    actor_user_id: int | None,
    event_type: str,
    event_data: dict[str, Any],
    previous_hash: str | None,
    created_at: datetime,
) -> str:
    payload = {
        "investigation_id": investigation_id,
        "evidence_id": evidence_id,
        "actor_user_id": actor_user_id,
        "event_type": event_type,
        "event_data": event_data,
        "previous_hash": previous_hash,
        "created_at": _normalized_timestamp(created_at),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@event.listens_for(InvestigationAuditEvent, "before_insert")
def validate_audit_event_hash(
    _mapper: Any,
    _connection: Any,
    audit_event: InvestigationAuditEvent,
) -> None:
    expected_hash = _calculate_event_hash(
        investigation_id=audit_event.investigation_id,
        evidence_id=audit_event.evidence_id,
        actor_user_id=audit_event.actor_user_id,
        event_type=audit_event.event_type,
        event_data=audit_event.event_data,
        previous_hash=audit_event.previous_hash,
        created_at=audit_event.created_at,
    )
    if not hmac.compare_digest(expected_hash, audit_event.event_hash):
        raise ValueError("Audit event hash does not match its contents")


async def append_audit_event(
    db: AsyncSession,
    *,
    investigation_id: int,
    evidence_id: int | None,
    actor_user_id: int | None,
    event_type: str,
    event_data: dict[str, Any],
) -> InvestigationAuditEvent:
    await db.execute(
        select(Investigation.id)
        .where(Investigation.id == investigation_id)
        .with_for_update()
    )
    last_event_result = await db.execute(
        select(InvestigationAuditEvent)
        .where(InvestigationAuditEvent.investigation_id == investigation_id)
        .order_by(InvestigationAuditEvent.id.desc())
        .limit(1)
    )
    last_event = last_event_result.scalar_one_or_none()
    previous_hash = last_event.event_hash if last_event else None
    created_at = datetime.now(timezone.utc)
    event_hash = _calculate_event_hash(
        investigation_id=investigation_id,
        evidence_id=evidence_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        event_data=event_data,
        previous_hash=previous_hash,
        created_at=created_at,
    )
    audit_event = InvestigationAuditEvent(
        investigation_id=investigation_id,
        evidence_id=evidence_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        event_data=event_data,
        previous_hash=previous_hash,
        event_hash=event_hash,
        created_at=created_at,
    )
    db.add(audit_event)
    await db.flush()
    return audit_event


def verify_event_chain(events: list[InvestigationAuditEvent]) -> int | None:
    expected_previous_hash: str | None = None
    for audit_event in events:
        if audit_event.previous_hash != expected_previous_hash:
            return audit_event.id
        expected_hash = _calculate_event_hash(
            investigation_id=audit_event.investigation_id,
            evidence_id=audit_event.evidence_id,
            actor_user_id=audit_event.actor_user_id,
            event_type=audit_event.event_type,
            event_data=audit_event.event_data,
            previous_hash=audit_event.previous_hash,
            created_at=audit_event.created_at,
        )
        if not hmac.compare_digest(expected_hash, audit_event.event_hash):
            return audit_event.id
        expected_previous_hash = audit_event.event_hash
    return None
