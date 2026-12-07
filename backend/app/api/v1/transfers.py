"""Redistribution (Module C): engine runs, transfer proposals and their approval workflow.

Recommendations never move stock. A proposal reserves donor stock only when an authorised user approves it
(constraints re-verified under row locks) and moves stock only when it is explicitly completed.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, or_, select

from app.api.deps import AuthUser, CurrentUser, DbSession, IdempotencyKey, Paging, require
from app.api.serializers import proposal_out, recommendation_out
from app.core.errors import NotFoundError
from app.core.permissions import INTELLIGENCE_RUN, TRANSFER_APPROVE, TRANSFER_COMPLETE, TRANSFER_CREATE
from app.models import TransferProposal
from app.models.enums import EngineName, RecommendationType, TransferStatus
from app.schemas.common import Page, ReasonRequest
from app.schemas.workflow import ProposalCreate, ProposalOut, RecommendationRunOut
from app.services import recommendations
from app.services import redistribution as service
from app.services.idempotency import run_idempotent

router = APIRouter(tags=["redistribution"])


@router.post("/redistribution/run", status_code=status.HTTP_201_CREATED,
             summary="Run the redistribution engine; replaces open transfer recommendations")
def run_engine(db: DbSession, current: Annotated[CurrentUser, Depends(require(INTELLIGENCE_RUN))]) -> dict[str, Any]:
    run = service.run_redistribution(db, user_id=current.id)
    db.commit()
    rows, total = recommendations.list_recommendations(db, rec_type=RecommendationType.TRANSFER, limit=100)
    return {
        "run": RecommendationRunOut.model_validate(run).model_dump(mode="json"),
        "recommendations": [recommendation_out(r).model_dump(mode="json") for r in rows],
        "total": total,
    }


@router.get("/redistribution/latest-run", summary="Most recent redistribution run summary")
def latest_run(db: DbSession, _: AuthUser) -> dict[str, Any] | None:
    run = recommendations.latest_run(db, EngineName.REDISTRIBUTION)
    return RecommendationRunOut.model_validate(run).model_dump(mode="json") if run else None


@router.get("/transfers", response_model=Page[ProposalOut])
def list_transfers(
    db: DbSession,
    paging: Paging,
    _: AuthUser,
    status_filter: Annotated[list[TransferStatus] | None, Query(alias="status")] = None,
    facility_id: int | None = None,
    medicine_id: int | None = None,
) -> Page[ProposalOut]:
    query = select(TransferProposal)
    if status_filter:
        query = query.where(TransferProposal.status.in_(status_filter))
    if facility_id is not None:
        query = query.where(or_(TransferProposal.source_facility_id == facility_id, TransferProposal.destination_facility_id == facility_id))
    if medicine_id is not None:
        query = query.where(TransferProposal.medicine_id == medicine_id)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(TransferProposal.id.desc()).limit(paging.limit).offset(paging.offset))
    return Page(items=[proposal_out(p) for p in rows], total=total, limit=paging.limit, offset=paging.offset)


@router.get("/transfers/{proposal_id}", response_model=ProposalOut, summary="Proposal with evidence, approval checks and outcome")
def get_transfer(proposal_id: int, db: DbSession, _: AuthUser) -> ProposalOut:
    proposal = db.get(TransferProposal, proposal_id)
    if proposal is None:
        raise NotFoundError(f"Transfer proposal {proposal_id} not found.")
    return proposal_out(proposal, detail=True)


@router.post("/transfers", response_model=ProposalOut, status_code=status.HTTP_201_CREATED,
             summary="Create a transfer proposal (re-validated against current stock; awaits approval)")
def create_transfer(
    body: ProposalCreate,
    db: DbSession,
    current: Annotated[CurrentUser, Depends(require(TRANSFER_CREATE))],
    idempotency_key: IdempotencyKey = None,
) -> dict:
    def operation():
        proposal = service.create_proposal(
            db, user=current.user, recommendation_id=body.recommendation_id, source_facility_id=body.source_facility_id,
            destination_facility_id=body.destination_facility_id, medicine_id=body.medicine_id, quantity=body.quantity,
            notes=body.notes, mode=body.mode, batch_id=body.batch_id,
        )
        db.flush()
        return proposal_out(proposal, detail=True)

    result, _ = run_idempotent(db, key=idempotency_key, user_id=current.id, endpoint="POST /transfers",
                               payload=body.model_dump(mode="json"), operation=operation, status_code=201)
    return result


def _transition(db, current: CurrentUser, idempotency_key: str | None, proposal_id: int, action: str, payload: dict, fn) -> dict:
    def operation():
        proposal = fn()
        db.flush()
        return proposal_out(proposal, detail=True)

    result, _ = run_idempotent(db, key=idempotency_key, user_id=current.id, endpoint=f"POST /transfers/{proposal_id}/{action}",
                               payload=payload, operation=operation)
    return result


@router.post("/transfers/{proposal_id}/approve", response_model=ProposalOut,
             summary="Approve: re-verify every constraint and reserve the donor batches")
def approve_transfer(
    proposal_id: int,
    db: DbSession,
    current: Annotated[CurrentUser, Depends(require(TRANSFER_APPROVE))],
    idempotency_key: IdempotencyKey = None,
) -> dict:
    return _transition(db, current, idempotency_key, proposal_id, "approve", {},
                       lambda: service.approve_proposal(db, user=current.user, proposal_id=proposal_id))


@router.post("/transfers/{proposal_id}/reject", response_model=ProposalOut)
def reject_transfer(
    proposal_id: int,
    body: ReasonRequest,
    db: DbSession,
    current: Annotated[CurrentUser, Depends(require(TRANSFER_APPROVE))],
    idempotency_key: IdempotencyKey = None,
) -> dict:
    return _transition(db, current, idempotency_key, proposal_id, "reject", body.model_dump(),
                       lambda: service.reject_proposal(db, user=current.user, proposal_id=proposal_id, reason=body.reason))


@router.post("/transfers/{proposal_id}/complete", response_model=ProposalOut,
             summary="Record dispatch and receipt: writes TRANSFER_OUT / TRANSFER_IN ledger entries")
def complete_transfer(
    proposal_id: int,
    db: DbSession,
    current: Annotated[CurrentUser, Depends(require(TRANSFER_COMPLETE))],
    idempotency_key: IdempotencyKey = None,
) -> dict:
    return _transition(db, current, idempotency_key, proposal_id, "complete", {},
                       lambda: service.complete_proposal(db, user=current.user, proposal_id=proposal_id))


@router.post("/transfers/{proposal_id}/cancel", response_model=ProposalOut, summary="Cancel and release any reservations")
def cancel_transfer(
    proposal_id: int,
    body: ReasonRequest,
    db: DbSession,
    current: Annotated[CurrentUser, Depends(require(TRANSFER_CREATE))],
    idempotency_key: IdempotencyKey = None,
) -> dict:
    return _transition(db, current, idempotency_key, proposal_id, "cancel", body.model_dump(),
                       lambda: service.cancel_proposal(db, user=current.user, proposal_id=proposal_id, reason=body.reason))
