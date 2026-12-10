"""Plain in-memory representation of the network that every engine operates on.

The service layer builds a ``NetworkState`` from the database; engines never touch the database, which
makes them deterministic, unit-testable and safe to run on modified copies (the what-if simulator).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from app.engine.compliance import PatientNeed
from app.engine.params import EngineParameters
from app.engine.projection import Lot
from app.models.enums import StorageRequirement


@dataclass(frozen=True)
class FacilityNode:
    id: int
    code: str
    name: str
    type: str
    latitude: float
    longitude: float
    has_cold_chain: bool
    # Compliance: who legally owns the facility's stock (None = not recorded, which blocks transfers).
    legal_entity_id: int | None = None
    legal_entity_name: str | None = None
    drug_licence_no: str | None = None
    district: str | None = None


@dataclass(frozen=True)
class MedicineInfo:
    id: int
    code: str
    name: str
    unit: str
    storage: StorageRequirement
    unit_cost: float
    is_essential: bool


@dataclass
class BatchState:
    batch_id: int
    batch_no: str
    quantity: int
    expiry_date: date
    manufacturing_date: date
    reserved_clinical: int = 0
    committed_transfer: int = 0

    @property
    def usable(self) -> int:
        return max(0, self.quantity - self.reserved_clinical - self.committed_transfer)

    def days_to_expiry(self, as_of: date) -> int:
        return (self.expiry_date - as_of).days

    def is_expired(self, as_of: date) -> bool:
        return self.expiry_date <= as_of


@dataclass
class InboundSupply:
    ref_type: str  # PO | TRANSFER | PROPOSED_TRANSFER | SIMULATED_ORDER
    ref_id: str
    label: str
    quantity: int
    eta: date
    expiry_date: date | None = None
    overdue: bool = False
    original_eta: date | None = None


@dataclass
class SeriesState:
    """One facility's position in one medicine."""

    facility_id: int
    medicine_id: int
    safety_stock: int
    review_period_days: int
    supplier_id: int
    supplier_name: str
    lead_time_days: int
    lead_time_variability_days: int
    batches: list[BatchState] = field(default_factory=list)
    inbound: list[InboundSupply] = field(default_factory=list)
    history: np.ndarray | None = None
    demand_override: float | None = None

    def physical(self, as_of: date) -> int:
        return sum(b.quantity for b in self.batches if not b.is_expired(as_of))

    def expired_quantity(self, as_of: date) -> int:
        return sum(b.quantity for b in self.batches if b.is_expired(as_of))

    def reserved_clinical(self, as_of: date) -> int:
        return sum(b.reserved_clinical for b in self.batches if not b.is_expired(as_of))

    def committed_outbound(self, as_of: date) -> int:
        return sum(b.committed_transfer for b in self.batches if not b.is_expired(as_of))

    def usable(self, as_of: date) -> int:
        return sum(b.usable for b in self.batches if not b.is_expired(as_of))

    def inbound_total(self) -> int:
        return sum(item.quantity for item in self.inbound)

    def has_overdue_inbound(self) -> bool:
        return any(item.overdue for item in self.inbound)

    def on_hand_lots(self, as_of: date) -> list[Lot]:
        return [
            Lot(
                lot_id=f"batch:{b.batch_id}",
                quantity=float(b.usable),
                expiry_date=b.expiry_date,
                available_from=as_of,
                kind="ON_HAND",
                batch_id=b.batch_id,
            )
            for b in self.batches
            if not b.is_expired(as_of) and b.usable > 0
        ]

    def inbound_lots(self, as_of: date, default_shelf_life_days: int) -> list[Lot]:
        lots = []
        for item in self.inbound:
            eta = max(item.eta, as_of)
            expiry = item.expiry_date or (eta + timedelta(days=default_shelf_life_days))
            lots.append(
                Lot(
                    lot_id=f"{item.ref_type.lower()}:{item.ref_id}",
                    quantity=float(item.quantity),
                    expiry_date=expiry,
                    available_from=eta,
                    kind=f"INBOUND_{item.ref_type}",
                )
            )
        return lots

    def lots(self, as_of: date, default_shelf_life_days: int) -> list[Lot]:
        return self.on_hand_lots(as_of) + self.inbound_lots(as_of, default_shelf_life_days)


@dataclass
class NetworkState:
    as_of: date
    params: EngineParameters
    facilities: dict[int, FacilityNode]
    medicines: dict[int, MedicineInfo]
    series: dict[tuple[int, int], SeriesState]
    # Forecast daily demand per series (filled by the forecasting step or from stored snapshots).
    demand: dict[tuple[int, int], float] = field(default_factory=dict)
    # Per-series backtest WAPE of the production method, used for confidence.
    series_wape: dict[tuple[int, int], float] = field(default_factory=dict)
    # Open patient-specific requests (compliance layer). Empty until the request workflow supplies them.
    patient_needs: list[PatientNeed] = field(default_factory=list)

    @property
    def history_end(self) -> date:
        return self.as_of - timedelta(days=1)

    def demand_for(self, key: tuple[int, int]) -> float:
        series = self.series[key]
        if series.demand_override is not None:
            return series.demand_override
        return self.demand.get(key, 0.0)

    def facilities_for_medicine(self, medicine_id: int) -> list[int]:
        return sorted(f for (f, m) in self.series if m == medicine_id)

    def medicine_subset(self, medicine_id: int) -> "NetworkState":
        """Deep copy restricted to one medicine, safe to mutate (simulation, greedy allocation)."""
        keys = [key for key in self.series if key[1] == medicine_id]
        return NetworkState(
            as_of=self.as_of,
            params=self.params,
            facilities=self.facilities,
            medicines=self.medicines,
            series={key: copy.deepcopy(self.series[key]) for key in keys},
            demand={key: self.demand[key] for key in keys if key in self.demand},
            series_wape={key: self.series_wape[key] for key in keys if key in self.series_wape},
            patient_needs=list(self.patient_needs),
        )
