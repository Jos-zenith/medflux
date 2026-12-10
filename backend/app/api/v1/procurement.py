"""Procurement (Module D): reorder recommendations and the purchase-order lifecycle."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select

from app.api.deps import AuthUser, CurrentUser, DbSession, IdempotencyKey, Paging, ensure_facility_scope, require
from app.api.serializers import order_out, recommendation_out
from app.core.errors import NotFoundError
from app.core.permissions import PROCUREMENT_ORDER, PROCUREMENT_RUN
from app.models import PurchaseOrder
from app.models.enums import EngineName, Priority, PurchaseOrderStatus, RecommendationStatus, RecommendationType
from app.schemas.common import Page
from app.schemas.workflow import OrderCreate, OrderOut, OrderUpdate, RecommendationRunOut
from app.services import procurement as service
from app.services import recommendations
from app.services.idempotency import run_idempotent
from app.services.settings_service import get_simulation_date

router = APIRouter(tags=["procurement"])


@router.post("/procurement/run", status_code=status.HTTP_201_CREATED,
             summary="Run the procurement engine (redistribution offsets applied first)")
def run_engine(db: DbSession, current: Annotated[CurrentUser, Depends(require(PROCUREMENT_RUN))]) -> dict[str, Any]:
    run = service.run_procurement(db, user_id=current.id)
    db.commit()
    rows, total = recommendations.list_recommendations(db, rec_type=RecommendationType.PROCUREMENT, limit=100)
    return {
        "run": RecommendationRunOut.model_validate(run).model_dump(mode="json"),
        "recommendations": [recommendation_out(r).model_dump(mode="json") for r in rows],
        "total": total,
    }


@router.get("/procurement/latest-run", summary="Most recent procurement run summary")
def latest_run(db: DbSession, _: AuthUser) -> dict[str, Any] | None:
    run = recommendations.latest_run(db, EngineName.PROCUREMENT)
    return RecommendationRunOut.model_validate(run).model_dump(mode="json") if run else None


@router.get("/procurement/recommendations", summary="Recommended orders with gross need, transfer offset and net order")
def list_recommended_orders(
    db: DbSession,
    paging: Paging,
    _: AuthUser,
    status_filter: Annotated[RecommendationStatus | None, Query(alias="status")] = RecommendationStatus.OPEN,
    priority: Priority | None = None,
    facility_id: int | None = None,
    medicine_id: int | None = None,
) -> dict[str, Any]:
    # Fetch the whole filtered set (a few hundred rows at most), rank it by urgency, then page: the urgency that
    # matters lives in each recommendation's evidence, so it cannot be sorted in SQL.
    rows, total = recommendations.list_recommendations(
        db, rec_type=RecommendationType.PROCUREMENT, status=status_filter, priority=priority, facility_id=facility_id,
        medicine_id=medicine_id, limit=100_000, offset=0,
    )
    as_of = get_simulation_date(db)
    ranked = service.ranked_rows(rows, as_of)
    return {
        "items": ranked[paging.offset : paging.offset + paging.limit],
        "total": total,
        "limit": paging.limit,
        "offset": paging.offset,
        "as_of": as_of.isoformat(),
        "simulated_data": True,
    }


@router.get("/procurement/recommendations/{recommendation_id}",
            summary="One recommended order: calculation, offsetting transfers and any order already raised")
def get_recommended_order(recommendation_id: int, db: DbSession, _: AuthUser) -> dict[str, Any]:
    rec = recommendations.get_recommendation(db, recommendation_id)
    return {**service.recommendation_detail(db, rec, get_simulation_date(db)), "simulated_data": True}


@router.get("/procurement/orders", response_model=Page[OrderOut])
def list_orders(
    db: DbSession,
    paging: Paging,
    _: AuthUser,
    status_filter: Annotated[list[PurchaseOrderStatus] | None, Query(alias="status")] = None,
    facility_id: int | None = None,
    supplier_id: int | None = None,
) -> Page[OrderOut]:
    query = select(PurchaseOrder)
    if status_filter:
        query = query.where(PurchaseOrder.status.in_(status_filter))
    if facility_id is not None:
        query = query.where(PurchaseOrder.facility_id == facility_id)
    if supplier_id is not None:
        query = query.where(PurchaseOrder.supplier_id == supplier_id)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    as_of = get_simulation_date(db)
    rows = db.scalars(query.order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.id.desc()).limit(paging.limit).offset(paging.offset))
    return Page(items=[order_out(o, as_of) for o in rows], total=total, limit=paging.limit, offset=paging.offset)


@router.get("/procurement/orders/{order_id}", response_model=OrderOut)
def get_order(order_id: int, db: DbSession, _: AuthUser) -> OrderOut:
    order = db.get(PurchaseOrder, order_id)
    if order is None:
        raise NotFoundError(f"Purchase order {order_id} not found.")
    return order_out(order, get_simulation_date(db))


@router.post("/procurement/orders", response_model=OrderOut, status_code=status.HTTP_201_CREATED,
             summary="Create a purchase order (from a recommendation or manually)")
def create_order(
    body: OrderCreate,
    db: DbSession,
    current: Annotated[CurrentUser, Depends(require(PROCUREMENT_ORDER))],
    idempotency_key: IdempotencyKey = None,
) -> dict:
    if body.facility_id is not None:
        ensure_facility_scope(current, body.facility_id, "order stock")

    def operation():
        order = service.create_purchase_order(
            db, user=current.user, recommendation_id=body.recommendation_id, facility_id=body.facility_id,
            supplier_id=body.supplier_id, items=[(i.medicine_id, i.quantity) for i in body.items], notes=body.notes,
            submit=body.submit,
        )
        db.flush()
        return order_out(order, get_simulation_date(db))

    result, _ = run_idempotent(db, key=idempotency_key, user_id=current.id, endpoint="POST /procurement/orders",
                               payload=body.model_dump(mode="json"), operation=operation, status_code=201)
    return result


@router.patch("/procurement/orders/{order_id}", response_model=OrderOut,
              summary="Advance an order (submit, confirm, receive into stock, cancel) or reschedule it")
def update_order(
    order_id: int,
    body: OrderUpdate,
    db: DbSession,
    current: Annotated[CurrentUser, Depends(require(PROCUREMENT_ORDER))],
    idempotency_key: IdempotencyKey = None,
) -> dict:
    order = db.get(PurchaseOrder, order_id)
    if order is None:
        raise NotFoundError(f"Purchase order {order_id} not found.")
    ensure_facility_scope(current, order.facility_id, "manage orders")
    receipts = (
        {line.item_id: line.model_dump(exclude_none=True, exclude={"item_id"}) for line in body.receipts} if body.receipts else None
    )

    def operation():
        updated = service.update_purchase_order(
            db, user=current.user, order_id=order_id, status=body.status, expected_date=body.expected_date, receipts=receipts,
        )
        db.flush()
        return order_out(updated, get_simulation_date(db))

    result, _ = run_idempotent(db, key=idempotency_key, user_id=current.id, endpoint=f"PATCH /procurement/orders/{order_id}",
                               payload=body.model_dump(mode="json"), operation=operation)
    return result
