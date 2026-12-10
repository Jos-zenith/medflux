"""Facilities, medicines, suppliers and the formulary (stock policies)."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, or_, select

from app.api.deps import AuthUser, CurrentUser, DbSession, Paging, require
from app.api.serializers import order_out, proposal_out
from app.core.errors import BusinessRuleViolation, ConflictError, NotFoundError
from app.core.permissions import CATALOGUE_MANAGE, FACILITY_MANAGE
from app.models import Facility, LegalEntity, Medicine, PurchaseOrder, StockPolicy, Supplier, TransferProposal, User
from app.models.enums import OPEN_PO_STATUSES, RiskLevel
from app.schemas.catalogue import (
    FacilityCreate,
    FacilityEntityOut,
    FacilityOut,
    FacilityUpdate,
    LegalEntityOut,
    LegalEntityWithFacilitiesOut,
    MedicineCreate,
    MedicineOut,
    MedicineUpdate,
    StockPolicyOut,
    StockPolicyUpdate,
    SupplierOut,
)
from app.schemas.common import Page, Schema
from app.services import expiry_engine
from app.services.audit import record_audit
from app.services.forecasting import run_forecasts
from app.services.inventory_queries import latest_series
from app.services.settings_service import get_simulation_date

router = APIRouter(tags=["network"])


class FacilitySummaryOut(FacilityOut):
    series: int
    risk_counts: dict[str, int]
    below_safety_stock: int


def _facility(db, facility_id: int) -> Facility:
    facility = db.get(Facility, facility_id)
    if facility is None:
        raise NotFoundError(f"Facility {facility_id} not found.")
    return facility


def _require_entity(db, legal_entity_id: int | None) -> None:
    if legal_entity_id is not None and db.get(LegalEntity, legal_entity_id) is None:
        raise BusinessRuleViolation(f"Legal entity {legal_entity_id} does not exist.")


def _medicine(db, medicine_id: int) -> Medicine:
    medicine = db.get(Medicine, medicine_id)
    if medicine is None:
        raise NotFoundError(f"Medicine {medicine_id} not found.")
    return medicine


@router.get("/facilities", response_model=list[FacilitySummaryOut], summary="Facilities with current risk summary")
def list_facilities(db: DbSession, _: AuthUser) -> list[FacilitySummaryOut]:
    rows, _run = latest_series(db)
    by_facility: dict[int, Counter] = {}
    below: Counter = Counter()
    for row in rows:
        by_facility.setdefault(row["facility_id"], Counter())[row["risk_level"]] += 1
        below[row["facility_id"]] += int(row["below_safety_stock"])
    result = []
    for facility in db.scalars(select(Facility).order_by(Facility.code)):
        counts = by_facility.get(facility.id, Counter())
        result.append(
            FacilitySummaryOut(
                **FacilityOut.model_validate(facility).model_dump(),
                series=sum(counts.values()),
                risk_counts={level.value: counts.get(level.value, 0) for level in RiskLevel},
                below_safety_stock=below[facility.id],
            )
        )
    return result


def _entity_out(entity: LegalEntity) -> LegalEntityOut:
    return LegalEntityOut.model_validate(entity)


@router.get("/legal-entities", response_model=list[LegalEntityWithFacilitiesOut],
            summary="Legal owners of facilities (transfers are routine only within one entity)")
def list_legal_entities(db: DbSession, _: AuthUser) -> list[LegalEntityWithFacilitiesOut]:
    facilities_by_entity: dict[int, list[dict]] = {}
    for facility in db.scalars(select(Facility).where(Facility.legal_entity_id.is_not(None)).order_by(Facility.code)):
        facilities_by_entity.setdefault(facility.legal_entity_id, []).append(
            {"id": facility.id, "code": facility.code, "name": facility.name, "drug_licence_no": facility.drug_licence_no,
             "district": facility.district}
        )
    return [
        LegalEntityWithFacilitiesOut(**_entity_out(entity).model_dump(), facilities=facilities_by_entity.get(entity.id, []))
        for entity in db.scalars(select(LegalEntity).order_by(LegalEntity.id))
    ]


@router.get("/facilities/{facility_id}/entity", response_model=FacilityEntityOut,
            summary="Who legally owns this facility, and what that means for transfers")
def facility_entity(facility_id: int, db: DbSession, _: AuthUser) -> FacilityEntityOut:
    facility = _facility(db, facility_id)
    entity = facility.legal_entity
    if entity is None:
        rule = "Ownership is not recorded, so this facility cannot take part in transfers until it is."
    else:
        rule = (
            f"Routine rebalancing is allowed only with other facilities owned by {entity.name}. "
            "Stock can reach or leave this facility from any other owner only through a patient-specific request."
        )
    return FacilityEntityOut(
        facility_id=facility.id,
        facility_name=facility.name,
        drug_licence_no=facility.drug_licence_no,
        district=facility.district,
        entity=_entity_out(entity) if entity else None,
        transfer_rule=rule,
    )


@router.get("/facilities/{facility_id}", summary="Facility detail: inventory, risk, expiry, transfers and orders")
def facility_detail(facility_id: int, db: DbSession, _: AuthUser) -> dict[str, Any]:
    facility = _facility(db, facility_id)
    as_of = get_simulation_date(db)
    rows, run = latest_series(db, facility_id=facility_id)
    batches, state = expiry_engine.at_risk(db, facility_id=facility_id)
    transfers = db.scalars(
        select(TransferProposal)
        .where(or_(TransferProposal.source_facility_id == facility_id, TransferProposal.destination_facility_id == facility_id))
        .order_by(TransferProposal.id.desc())
        .limit(20)
    )
    orders = db.scalars(
        select(PurchaseOrder)
        .where(PurchaseOrder.facility_id == facility_id)
        .order_by(PurchaseOrder.status.in_(OPEN_PO_STATUSES).desc(), PurchaseOrder.expected_date.desc())
        .limit(20)
    )
    staff = db.scalars(select(User).where(User.facility_id == facility_id, User.is_active.is_(True)))
    return {
        "facility": FacilityOut.model_validate(facility).model_dump(mode="json"),
        "as_of": as_of.isoformat(),
        "forecast_run_id": run.id,
        "risk_counts": {level.value: sum(1 for r in rows if r["risk_level"] == level.value) for level in RiskLevel},
        "series": rows,
        "expiry_at_risk": [
            {**a.to_dict(), "medicine_name": state.medicines[a.medicine_id].name, "unit": state.medicines[a.medicine_id].unit}
            for a in batches
        ],
        "expiry_value_at_risk": round(sum(a.value_at_risk for a in batches if a.status.value != "EXPIRED"), 2),
        "transfers": [proposal_out(t).model_dump(mode="json") for t in transfers],
        "purchase_orders": [order_out(o, as_of).model_dump(mode="json") for o in orders],
        "staff": [{"id": u.id, "name": u.name, "role": u.role.name} for u in staff],
        "simulated_data": True,
    }


@router.post("/facilities", response_model=FacilityOut, status_code=status.HTTP_201_CREATED)
def create_facility(
    body: FacilityCreate, db: DbSession, current: Annotated[CurrentUser, Depends(require(FACILITY_MANAGE))]
) -> FacilityOut:
    if db.scalar(select(Facility).where(Facility.code == body.code)):
        raise ConflictError(f"Facility code {body.code} already exists.")
    _require_entity(db, body.legal_entity_id)
    facility = Facility(**body.model_dump(), is_active=True)
    db.add(facility)
    db.flush()
    record_audit(db, user_id=current.id, action="FACILITY_CREATED", entity_type="facility", entity_id=facility.id,
                 details=body.model_dump(mode="json"))
    db.commit()
    db.refresh(facility)  # reload the joined legal-entity relationship (sessions do not expire on commit)
    return FacilityOut.model_validate(facility)


@router.patch("/facilities/{facility_id}", response_model=FacilityOut)
def update_facility(
    facility_id: int, body: FacilityUpdate, db: DbSession, current: Annotated[CurrentUser, Depends(require(FACILITY_MANAGE))]
) -> FacilityOut:
    facility = _facility(db, facility_id)
    changes = body.model_dump(exclude_none=True)
    _require_entity(db, changes.get("legal_entity_id"))
    for name, value in changes.items():
        setattr(facility, name, value)
    record_audit(db, user_id=current.id, action="FACILITY_UPDATED", entity_type="facility", entity_id=facility.id,
                 details=body.model_dump(mode="json", exclude_none=True))
    db.commit()
    db.refresh(facility)  # an ownership change must show the new owner, not the relationship loaded before
    return FacilityOut.model_validate(facility)


@router.get("/medicines", response_model=Page[MedicineOut])
def list_medicines(
    db: DbSession,
    paging: Paging,
    _: AuthUser,
    q: Annotated[str | None, Query(max_length=60)] = None,
    therapeutic_class: str | None = None,
    essential: bool | None = None,
) -> Page[MedicineOut]:
    query = select(Medicine)
    if q:
        like = f"%{q.strip()}%"
        query = query.where(or_(Medicine.generic_name.ilike(like), Medicine.code.ilike(like), Medicine.therapeutic_class.ilike(like)))
    if therapeutic_class:
        query = query.where(Medicine.therapeutic_class == therapeutic_class)
    if essential is not None:
        query = query.where(Medicine.is_essential.is_(essential))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(Medicine.code).limit(paging.limit).offset(paging.offset))
    return Page(items=[MedicineOut.model_validate(m) for m in rows], total=total, limit=paging.limit, offset=paging.offset)


@router.get("/medicines/{medicine_id}", summary="Medicine detail with its position at every facility")
def medicine_detail(medicine_id: int, db: DbSession, _: AuthUser) -> dict[str, Any]:
    medicine = _medicine(db, medicine_id)
    rows, run = latest_series(db, medicine_id=medicine_id, sort="facility")
    policies = db.scalars(select(StockPolicy).where(StockPolicy.medicine_id == medicine_id))
    suppliers = {p.supplier_id: p.supplier for p in policies}
    return {
        "medicine": MedicineOut.model_validate(medicine).model_dump(mode="json"),
        "forecast_run_id": run.id,
        "network": rows,
        "network_totals": {
            "usable_stock": sum(r["usable_stock"] for r in rows),
            "daily_demand": round(sum(r["forecast_daily_demand"] for r in rows), 3),
            "facilities": len(rows),
            "at_risk": sum(1 for r in rows if r["risk_level"] in ("CRITICAL", "HIGH")),
        },
        "suppliers": [SupplierOut.model_validate(s).model_dump() for s in suppliers.values()],
        "simulated_data": True,
    }


@router.post("/medicines", response_model=MedicineOut, status_code=status.HTTP_201_CREATED)
def create_medicine(
    body: MedicineCreate, db: DbSession, current: Annotated[CurrentUser, Depends(require(CATALOGUE_MANAGE))]
) -> MedicineOut:
    if db.scalar(select(Medicine).where(Medicine.code == body.code)):
        raise ConflictError(f"Medicine code {body.code} already exists.")
    duplicate = db.scalar(
        select(Medicine).where(
            func.lower(Medicine.generic_name) == body.generic_name.lower(),
            func.lower(Medicine.strength) == body.strength.lower(),
            func.lower(Medicine.dosage_form) == body.dosage_form.lower(),
        )
    )
    if duplicate:
        raise ConflictError(f"{duplicate.display_name} already exists as {duplicate.code}.")
    medicine = Medicine(**body.model_dump(exclude={"unit_cost"}), unit_cost=Decimal(str(body.unit_cost)))
    db.add(medicine)
    db.flush()
    record_audit(db, user_id=current.id, action="MEDICINE_CREATED", entity_type="medicine", entity_id=medicine.id,
                 details=body.model_dump(mode="json"))
    db.commit()
    return MedicineOut.model_validate(medicine)


@router.patch("/medicines/{medicine_id}", response_model=MedicineOut)
def update_medicine(
    medicine_id: int, body: MedicineUpdate, db: DbSession, current: Annotated[CurrentUser, Depends(require(CATALOGUE_MANAGE))]
) -> MedicineOut:
    medicine = _medicine(db, medicine_id)
    changes = body.model_dump(exclude_none=True)
    if "unit_cost" in changes:
        changes["unit_cost"] = Decimal(str(changes["unit_cost"]))
    for name, value in changes.items():
        setattr(medicine, name, value)
    record_audit(db, user_id=current.id, action="MEDICINE_UPDATED", entity_type="medicine", entity_id=medicine.id,
                 details=body.model_dump(mode="json", exclude_none=True))
    db.commit()
    return MedicineOut.model_validate(medicine)


@router.get("/suppliers", response_model=list[SupplierOut])
def list_suppliers(db: DbSession, _: AuthUser) -> list[SupplierOut]:
    return [SupplierOut.model_validate(s) for s in db.scalars(select(Supplier).order_by(Supplier.code))]


def _policy_out(policy: StockPolicy) -> StockPolicyOut:
    return StockPolicyOut(
        id=policy.id, facility_id=policy.facility_id, medicine_id=policy.medicine_id, safety_stock=policy.safety_stock,
        review_period_days=policy.review_period_days, supplier_id=policy.supplier_id, supplier_name=policy.supplier.name,
        lead_time_days=policy.supplier.lead_time_days,
    )


@router.get("/stock-policies", response_model=list[StockPolicyOut], summary="Formulary entries (one per series)")
def list_policies(
    db: DbSession, _: AuthUser, facility_id: int | None = None, medicine_id: int | None = None
) -> list[StockPolicyOut]:
    query = select(StockPolicy)
    if facility_id is not None:
        query = query.where(StockPolicy.facility_id == facility_id)
    if medicine_id is not None:
        query = query.where(StockPolicy.medicine_id == medicine_id)
    return [_policy_out(p) for p in db.scalars(query.order_by(StockPolicy.id))]


class StockPolicyCreate(Schema):
    facility_id: int
    medicine_id: int
    safety_stock: int
    review_period_days: int = 7
    supplier_id: int


@router.post("/stock-policies", response_model=StockPolicyOut, status_code=status.HTTP_201_CREATED)
def create_policy(
    body: StockPolicyCreate, db: DbSession, current: Annotated[CurrentUser, Depends(require(CATALOGUE_MANAGE))]
) -> StockPolicyOut:
    _facility(db, body.facility_id)
    _medicine(db, body.medicine_id)
    if db.get(Supplier, body.supplier_id) is None:
        raise NotFoundError(f"Supplier {body.supplier_id} not found.")
    if body.safety_stock < 0 or body.review_period_days < 1:
        raise BusinessRuleViolation("Safety stock must be ≥ 0 and review period ≥ 1 day.")
    if db.scalar(select(StockPolicy).where(StockPolicy.facility_id == body.facility_id, StockPolicy.medicine_id == body.medicine_id)):
        raise ConflictError("This medicine is already on the facility's formulary.")
    policy = StockPolicy(**body.model_dump())
    db.add(policy)
    db.flush()
    record_audit(db, user_id=current.id, action="FORMULARY_ADDED", entity_type="stock_policy", entity_id=policy.id,
                 details=body.model_dump())
    run_forecasts(db, user_id=current.id, trigger=f"FORMULARY_ADDED:{policy.id}")
    db.commit()
    db.refresh(policy)
    return _policy_out(policy)


@router.patch("/stock-policies/{policy_id}", response_model=StockPolicyOut)
def update_policy(
    policy_id: int, body: StockPolicyUpdate, db: DbSession, current: Annotated[CurrentUser, Depends(require(CATALOGUE_MANAGE))]
) -> StockPolicyOut:
    policy = db.get(StockPolicy, policy_id)
    if policy is None:
        raise NotFoundError(f"Stock policy {policy_id} not found.")
    changes = body.model_dump(exclude_none=True)
    if "supplier_id" in changes and db.get(Supplier, changes["supplier_id"]) is None:
        raise NotFoundError(f"Supplier {changes['supplier_id']} not found.")
    before = {"safety_stock": policy.safety_stock, "review_period_days": policy.review_period_days, "supplier_id": policy.supplier_id}
    for name, value in changes.items():
        setattr(policy, name, value)
    record_audit(db, user_id=current.id, action="STOCK_POLICY_UPDATED", entity_type="stock_policy", entity_id=policy.id,
                 details={"before": before, "after": changes})
    db.flush()
    run_forecasts(db, user_id=current.id, trigger=f"STOCK_POLICY_UPDATED:{policy.id}")
    db.commit()
    db.refresh(policy)
    return _policy_out(policy)
