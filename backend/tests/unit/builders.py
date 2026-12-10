"""Helpers to build small in-memory networks for engine unit tests."""

from __future__ import annotations

from datetime import date, timedelta

from app.engine.network import BatchState, FacilityNode, InboundSupply, MedicineInfo, NetworkState, SeriesState
from app.engine.params import EngineParameters
from app.models.enums import StorageRequirement

AS_OF = date(2026, 12, 1)

# Two facilities ~50 km apart (transit: 1 dispatch day + 1 driving day = 2 days) and a remote one.
# A, B, C and Far belong to one legal entity, so routine rebalancing between them is permitted.
OWNER = {"legal_entity_id": 1, "legal_entity_name": "Test Health Network"}
FACILITY_A = FacilityNode(1, "FAC-A", "Facility A", "REFERRAL_HOSPITAL", -1.000, 36.800, True, **OWNER, drug_licence_no="DL-A")
FACILITY_B = FacilityNode(2, "FAC-B", "Facility B", "DISTRICT_HOSPITAL", -1.350, 36.950, True, **OWNER, drug_licence_no="DL-B")
FACILITY_C = FacilityNode(3, "FAC-C", "Facility C", "HEALTH_CENTRE", -1.100, 36.900, False, **OWNER)
FACILITY_FAR = FacilityNode(4, "FAC-F", "Facility Far", "CLINIC", -6.000, 39.000, True, **OWNER)
# Independently owned, ~25 km from A: logistically an ideal donor, legally a different entity.
FACILITY_PRIVATE = FacilityNode(
    5, "FAC-P", "Facility Private", "DISTRICT_HOSPITAL", -1.200, 36.850, True,
    legal_entity_id=2, legal_entity_name="Private Hospital Trust", drug_licence_no="DL-P",
)
# Ownership never recorded.
FACILITY_UNOWNED = FacilityNode(6, "FAC-U", "Facility Unowned", "DISTRICT_HOSPITAL", -1.250, 36.900, True)

MEDICINE_X = MedicineInfo(1, "MED-X", "Medicine X 500 mg tablet", "pack", StorageRequirement.ROOM_TEMPERATURE, 2.0, True)
MEDICINE_COLD = MedicineInfo(2, "MED-C", "Vaccine Y 10-dose vial", "vial", StorageRequirement.REFRIGERATED, 5.0, True)


def batch(batch_id: int, quantity: int, expires_in: int, **kwargs) -> BatchState:
    return BatchState(
        batch_id=batch_id,
        batch_no=f"B-{batch_id}",
        quantity=quantity,
        expiry_date=AS_OF + timedelta(days=expires_in),
        manufacturing_date=AS_OF - timedelta(days=365),
        **kwargs,
    )


def series(
    facility_id: int,
    medicine_id: int,
    batches: list[BatchState],
    *,
    safety_stock: int,
    lead_time: int = 14,
    review: int = 7,
    inbound: list[InboundSupply] | None = None,
) -> SeriesState:
    return SeriesState(
        facility_id=facility_id,
        medicine_id=medicine_id,
        safety_stock=safety_stock,
        review_period_days=review,
        supplier_id=1,
        supplier_name="Supplier One",
        lead_time_days=lead_time,
        lead_time_variability_days=2,
        batches=batches,
        inbound=inbound or [],
    )


def network(series_list: list[SeriesState], demand: dict[tuple[int, int], float], params: EngineParameters | None = None) -> NetworkState:
    facilities = {f.id: f for f in (FACILITY_A, FACILITY_B, FACILITY_C, FACILITY_FAR, FACILITY_PRIVATE, FACILITY_UNOWNED)}
    medicines = {m.id: m for m in (MEDICINE_X, MEDICINE_COLD)}
    return NetworkState(
        as_of=AS_OF,
        params=params or EngineParameters(),
        facilities=facilities,
        medicines=medicines,
        series={(s.facility_id, s.medicine_id): s for s in series_list},
        demand=demand,
    )


def prd_example() -> NetworkState:
    """PRD worked example: A has 5 units at 1.25/day; B has 100 units at 2/day, 30 of them projected unconsumed."""
    a = series(1, 1, [batch(10, 5, 300)], safety_stock=3)
    b = series(2, 1, [batch(20, 80, 25), batch(21, 20, 400)], safety_stock=20)
    return network([a, b], {(1, 1): 1.25, (2, 1): 2.0})
