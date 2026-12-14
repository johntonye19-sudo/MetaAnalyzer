import hashlib
import hmac
import logging
import os
from pathlib import Path
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.investigations import authorized_investigation
from app.auth.dependencies import get_current_subject
from app.core.celery_app import celery_app
from app.core.config import get_settings
from app.core.database import get_db
from app.investigations.audit import append_audit_event
from app.investigations.entities import Investigation
from app.investigations.evidence import Evidence
from app.investigations.evidence_schemas import EvidenceResponse

router = APIRouter(prefix="/api/investigations", tags=["evidence"])
CHUNK_SIZE = 1024 * 1024
logger = logging.getLogger(__name__)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as evidence_file:
        while chunk := evidence_file.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


async def _record_integrity_failure(
    db: AsyncSession,
    *,
    investigation_id: int,
    evidence: Evidence,
    actor_user_id: int,
    reason: str,
    actual_sha256: str | None = None,
) -> None:
    event_data: dict[str, str] = {"reason": reason, "expected_sha256": evidence.sha256}
    if actual_sha256 is not None:
        event_data["actual_sha256"] = actual_sha256
    await append_audit_event(
        db,
        investigation_id=investigation_id,
        evidence_id=evidence.id,
        actor_user_id=actor_user_id,
        event_type="evidence.integrity_check_failed",
        event_data=event_data,
    )
    await db.commit()


@router.post(
    "/{investigation_id}/evidence",
    response_model=EvidenceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_evidence(
    file: UploadFile = File(...),
    investigation: Investigation = Depends(authorized_investigation),
    subject: str = Depends(get_current_subject),
    db: AsyncSession = Depends(get_db),
) -> Evidence:
    filename = file.filename or ""
    if not filename or len(filename) > 255:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Filename must be 1 to 255 characters")

    settings = get_settings()
    max_size = settings.max_upload_size_mb * 1024 * 1024
    evidence_id = uuid4().hex
    relative_key = f"{investigation.id}/{evidence_id}.bin"
    storage_root = Path(settings.storage_root)
    destination = storage_root / relative_key
    temporary_key = f"{investigation.id}/.{evidence_id}.part"
    temporary = storage_root / temporary_key
    destination.parent.mkdir(parents=True, exist_ok=True)

    digest = hashlib.sha256()
    size_bytes = 0
    stored_path: Path | None = None
    record_committed = False
    try:
        async with await anyio.open_file(temporary, "xb") as output:
            while chunk := await file.read(CHUNK_SIZE):
                size_bytes += len(chunk)
                if size_bytes > max_size:
                    raise HTTPException(
                        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        f"Evidence exceeds the {settings.max_upload_size_mb} MB upload limit",
                    )
                digest.update(chunk)
                await output.write(chunk)

        os.link(temporary, destination)
        stored_path = destination
        temporary.unlink()
        os.chmod(destination, 0o440)

        evidence = Evidence(
            investigation_id=investigation.id,
            uploaded_by_id=int(subject),
            original_filename=filename,
            media_type=file.content_type or "application/octet-stream",
            size_bytes=size_bytes,
            sha256=digest.hexdigest(),
            storage_key=relative_key,
        )
        db.add(evidence)
        await db.flush()
        await append_audit_event(
            db,
            investigation_id=investigation.id,
            evidence_id=evidence.id,
            actor_user_id=int(subject),
            event_type="evidence.uploaded",
            event_data={
                "filename": filename,
                "media_type": evidence.media_type,
                "size_bytes": size_bytes,
                "sha256": evidence.sha256,
            },
        )
        await db.commit()
        record_committed = True
        try:
            celery_app.send_task("metaanalyzer.extract_evidence_metadata", args=[evidence.id])
        except Exception:
            logger.exception("Could not enqueue metadata extraction for evidence %s", evidence.id)
            evidence.analysis_status = "queue_failed"
            evidence.analysis_error = "Metadata analysis could not be queued"
            await append_audit_event(
                db,
                investigation_id=investigation.id,
                evidence_id=evidence.id,
                actor_user_id=int(subject),
                event_type="analysis.queue_failed",
                event_data={"reason": "metadata_analysis_could_not_be_queued"},
            )
            await db.commit()
        return evidence
    except Exception:
        await db.rollback()
        temporary.unlink(missing_ok=True)
        if stored_path is not None and not record_committed:
            stored_path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


@router.get("/{investigation_id}/evidence", response_model=list[EvidenceResponse])
async def list_evidence(
    investigation: Investigation = Depends(authorized_investigation),
    db: AsyncSession = Depends(get_db),
) -> list[Evidence]:
    result = await db.execute(
        select(Evidence)
        .where(Evidence.investigation_id == investigation.id)
        .order_by(Evidence.created_at.desc())
    )
    return list(result.scalars().all())


@router.get("/{investigation_id}/evidence/{evidence_id}/download")
async def download_evidence(
    evidence_id: int,
    investigation: Investigation = Depends(authorized_investigation),
    subject: str = Depends(get_current_subject),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    result = await db.execute(
        select(Evidence).where(
            Evidence.id == evidence_id,
            Evidence.investigation_id == investigation.id,
        )
    )
    evidence = result.scalar_one_or_none()
    if evidence is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Evidence not found")

    storage_root = Path(get_settings().storage_root).resolve()
    evidence_path = (storage_root / evidence.storage_key).resolve()
    if not evidence_path.is_relative_to(storage_root) or not evidence_path.is_file():
        logger.error("Evidence storage path is invalid or missing for record %s", evidence.id)
        await _record_integrity_failure(
            db,
            investigation_id=investigation.id,
            evidence=evidence,
            actor_user_id=int(subject),
            reason="stored_file_missing_or_invalid",
        )
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Evidence integrity verification failed")

    try:
        actual_sha256 = await anyio.to_thread.run_sync(_sha256_file, evidence_path)
    except OSError:
        logger.exception("Could not read evidence record %s for integrity verification", evidence.id)
        await _record_integrity_failure(
            db,
            investigation_id=investigation.id,
            evidence=evidence,
            actor_user_id=int(subject),
            reason="stored_file_unreadable",
        )
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Evidence integrity verification failed")

    if not hmac.compare_digest(actual_sha256, evidence.sha256):
        logger.error("Evidence hash mismatch for record %s", evidence.id)
        await _record_integrity_failure(
            db,
            investigation_id=investigation.id,
            evidence=evidence,
            actor_user_id=int(subject),
            reason="sha256_mismatch",
            actual_sha256=actual_sha256,
        )
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Evidence integrity verification failed")

    await append_audit_event(
        db,
        investigation_id=investigation.id,
        evidence_id=evidence.id,
        actor_user_id=int(subject),
        event_type="evidence.download_requested",
        event_data={"sha256": evidence.sha256, "size_bytes": evidence.size_bytes},
    )
    await db.commit()

    return FileResponse(
        evidence_path,
        media_type="application/octet-stream",
        filename=evidence.original_filename,
        headers={"X-Evidence-SHA256": evidence.sha256},
    )
