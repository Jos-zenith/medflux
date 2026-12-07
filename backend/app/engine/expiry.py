"""Module B — batch-level expiry intelligence using FEFO allocation of forecast demand.

For each batch the engine projects how much of it the facility will consume before it expires, given the
facility's other batches (consumed in First-Expiry-First-Out order), confirmed inbound supply and forecast
demand. Whatever remains at expiry is the batch's potential surplus (wastage exposure).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date

from app.engine.network import NetworkState
from app.engine.projection import horizon_to_cover, project_inventory
from app.engine.risk import classify_expiry
from app.models.enums import ExpiryRisk


@dataclass
class BatchExpiryAssessment:
    batch_id: int
    batch_no: str
    facility_id: int
    medicine_id: int
    quantity: int
    reserved_clinical: int
    committed_transfer: int
    expiry_date: date
    manufacturing_date: date
    days_to_expiry: int
    status: ExpiryRisk
    fefo_rank: int | None
    daily_demand: float
    expected_consumption: float
    potential_surplus: float
    unit_cost: float

    @property
    def value_at_risk(self) -> float:
        return self.potential_surplus * self.unit_cost

    def to_dict(self) -> dict:
        data = asdict(self)
        data["expiry_date"] = self.expiry_date.isoformat()
        data["manufacturing_date"] = self.manufacturing_date.isoformat()
        data["status"] = self.status.value
        data["expected_consumption"] = round(self.expected_consumption, 2)
        data["potential_surplus"] = round(self.potential_surplus, 2)
        data["value_at_risk"] = round(self.value_at_risk, 2)
        data["daily_demand"] = round(self.daily_demand, 3)
        return data


def assess_series_expiry(state: NetworkState, key: tuple[int, int]) -> list[BatchExpiryAssessment]:
    series = state.series[key]
    as_of = state.as_of
    params = state.params
    demand = state.demand_for(key)
    unit_cost = state.medicines[key[1]].unit_cost

    lots = series.lots(as_of, params.forecast.assumed_shelf_life_days_for_inbound)
    projection = (
        project_inventory(lots, demand, as_of, horizon_to_cover(lots, as_of, minimum=1), record_points=False)
        if lots
        else None
    )
    live = sorted((b for b in series.batches if not b.is_expired(as_of)), key=lambda b: (b.expiry_date, b.batch_id))
    fefo_rank = {batch.batch_id: rank for rank, batch in enumerate(live, start=1)}

    assessments = []
    for batch in series.batches:
        days = batch.days_to_expiry(as_of)
        status = classify_expiry(days, params.expiry)
        if status == ExpiryRisk.EXPIRED:
            expected, surplus = 0.0, float(batch.quantity)
        else:
            outcome = projection.lots.get(f"batch:{batch.batch_id}") if projection else None
            consumed = outcome.consumed if outcome else 0.0
            wasted = outcome.wasted if outcome else 0.0
            # Clinically reserved units are allocated to known use; committed transfer units leave the facility.
            expected, surplus = consumed + batch.reserved_clinical, wasted
        assessments.append(
            BatchExpiryAssessment(
                batch_id=batch.batch_id,
                batch_no=batch.batch_no,
                facility_id=key[0],
                medicine_id=key[1],
                quantity=batch.quantity,
                reserved_clinical=batch.reserved_clinical,
                committed_transfer=batch.committed_transfer,
                expiry_date=batch.expiry_date,
                manufacturing_date=batch.manufacturing_date,
                days_to_expiry=days,
                status=status,
                fefo_rank=fefo_rank.get(batch.batch_id),
                daily_demand=demand,
                expected_consumption=expected,
                potential_surplus=surplus,
                unit_cost=unit_cost,
            )
        )
    return assessments


def assess_network_expiry(state: NetworkState) -> list[BatchExpiryAssessment]:
    results: list[BatchExpiryAssessment] = []
    for key in sorted(state.series):
        results.extend(assess_series_expiry(state, key))
    return results
