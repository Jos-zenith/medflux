"""Transport estimation between facilities: distance, transit time, cost and cold-chain feasibility."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.engine.network import FacilityNode
from app.engine.params import TransferParams
from app.models.enums import StorageRequirement

EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


@dataclass
class TransportEstimate:
    straight_line_km: float
    road_km: float
    drive_hours: float
    transit_days: int
    cost: float
    cold_chain_required: bool
    storage_ok: bool
    transit_ok: bool
    storage_issues: list[str] = field(default_factory=list)
    transit_issues: list[str] = field(default_factory=list)

    @property
    def feasible(self) -> bool:
        return self.storage_ok and self.transit_ok

    def to_dict(self) -> dict:
        return {
            "straight_line_km": round(self.straight_line_km, 1),
            "road_km": round(self.road_km, 1),
            "drive_hours": round(self.drive_hours, 2),
            "transit_days": self.transit_days,
            "cost": round(self.cost, 2),
            "cold_chain_required": self.cold_chain_required,
            "storage_ok": self.storage_ok,
            "transit_ok": self.transit_ok,
            "storage_issues": self.storage_issues,
            "transit_issues": self.transit_issues,
        }


def estimate_transport(
    source: FacilityNode, destination: FacilityNode, storage: StorageRequirement, params: TransferParams
) -> TransportEstimate:
    straight = haversine_km(source.latitude, source.longitude, destination.latitude, destination.longitude)
    road = straight * params.road_distance_factor
    hours = road / params.average_speed_kmh
    transit_days = params.dispatch_days + max(1, math.ceil(hours / params.driving_hours_per_day))
    cold_chain = storage == StorageRequirement.REFRIGERATED
    cost = params.cost_base + params.cost_per_km * road + (params.cold_chain_surcharge if cold_chain else 0.0)

    storage_issues: list[str] = []
    if cold_chain:
        if not source.has_cold_chain:
            storage_issues.append(f"{source.name} has no validated cold-chain dispatch capability.")
        if not destination.has_cold_chain:
            storage_issues.append(f"{destination.name} has no cold-chain storage for a refrigerated medicine.")
        if hours > params.cold_chain_max_drive_hours:
            storage_issues.append(
                f"Drive time {hours:.1f} h exceeds the validated cold-box duration of "
                f"{params.cold_chain_max_drive_hours:.0f} h."
            )
    transit_issues: list[str] = []
    if transit_days > params.max_transit_days:
        transit_issues.append(f"Transit time {transit_days} days exceeds the maximum of {params.max_transit_days} days.")

    return TransportEstimate(
        straight_line_km=straight,
        road_km=road,
        drive_hours=hours,
        transit_days=transit_days,
        cost=cost,
        cold_chain_required=cold_chain,
        storage_ok=not storage_issues,
        transit_ok=not transit_issues,
        storage_issues=storage_issues,
        transit_issues=transit_issues,
    )
