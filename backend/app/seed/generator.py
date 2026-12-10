"""Deterministic synthetic dataset for the MedFlux simulation environment.

Same seed + same anchor date => identical dataset => identical engine results. Alongside randomised
variation (facility scale, weekday and seasonal patterns, overdispersed noise, demand spikes, data gaps,
uneven stock distribution, near-expiry batches, supplier delays), connected scenarios are seeded
deliberately so that the full DETECT → INVESTIGATE → OPTIMISE → RECOMMEND → APPROVE workflow can be shown.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
from sqlalchemy import insert, text
from sqlalchemy.orm import Session

from app.core.permissions import DEFAULT_ROLES
from app.core.security import hash_password
from app.engine.params import EngineParameters
from app.models import (
    AuditLog,
    Base,
    ConsumptionRecord,
    Facility,
    InventoryBatch,
    LegalEntity,
    Medicine,
    PurchaseOrder,
    PurchaseOrderItem,
    Role,
    SimulationScenario,
    StockMovement,
    StockPolicy,
    StockReservation,
    Supplier,
    TransferItem,
    TransferProposal,
    User,
)
from app.models.enums import (
    ConsumptionSource,
    FacilityType,
    LegalityMode,
    MovementType,
    PurchaseOrderStatus,
    ReservationKind,
    ReservationStatus,
    RoleCode,
    StorageRequirement,
    TransferMode,
    TransferStatus,
)
from app.seed.catalogue import (
    DEMO_PASSWORD,
    FACILITIES,
    LEGAL_ENTITIES,
    MEDICINES,
    SUPPLIERS,
    USERS,
    FacilitySeed,
    MedicineSeed,
)
from app.services.settings_service import save_engine_parameters, set_simulation_date

HISTORY_DAYS = 90
SMALL_FACILITY_TYPES = {FacilityType.HEALTH_CENTRE, FacilityType.CLINIC}


@dataclass
class DemoSeries:
    """A hand-specified series used by the connected demonstration scenarios."""

    rates: list[tuple[int, int, float]]  # (start_day, end_day_exclusive, mean units/day)
    batches: list[tuple[int, int]]  # (quantity, days until expiry)
    safety_stock: int
    reservation: tuple[int, str] | None = None
    missing_days: list[int] = field(default_factory=list)  # indexes counted back from the most recent day


DEMO_SERIES: dict[tuple[str, str], DemoSeries] = {
    # Main scenario — Ceftriaxone: A critical, B surplus with an expiring batch, C monitor, D alternative donor.
    ("FAC-01", "MED-003"): DemoSeries([(0, 60, 11.0), (60, 90, 14.0)], [(40, 210)], 70),
    ("FAC-02", "MED-003"): DemoSeries([(0, 90, 6.0)], [(380, 45), (240, 400)], 30),
    ("FAC-03", "MED-003"): DemoSeries([(0, 90, 8.0)], [(100, 300)], 40, reservation=(20, "Scheduled surgical list (week 49)")),
    ("FAC-04", "MED-003"): DemoSeries([(0, 90, 5.0)], [(300, 380)], 25),
    # Cold-chain scenario — Oxytocin: Hillcrest critical; Northfield feasible; Valley too far for a cold box.
    ("FAC-05", "MED-028"): DemoSeries([(0, 90, 30.0)], [(70, 200)], 150, reservation=(10, "Scheduled caesarean sections")),
    ("FAC-02", "MED-028"): DemoSeries([(0, 90, 5.0)], [(500, 60), (300, 500)], 25),
    ("FAC-10", "MED-028"): DemoSeries([(0, 90, 1.5)], [(400, 300)], 10),
    # Outbreak — ORS demand spike at Southbank in the last six days.
    ("FAC-07", "MED-032"): DemoSeries([(0, 84, 8.0), (84, 90, 30.0)], [(150, 400)], 60),
    # Inbound supply already covers a shortage: risk and procurement must account for the open PO.
    ("FAC-03", "MED-001"): DemoSeries([(0, 90, 40.0)], [(100, 300)], 200),
    # Missing consumption records — data-quality warning.
    ("FAC-09", "MED-016"): DemoSeries([(0, 90, 16.0)], [(420, 260)], 110, missing_days=list(range(3, 15))),
    # Expired stock awaiting write-off.
    ("FAC-10", "MED-011"): DemoSeries([(0, 90, 15.0)], [(120, -2), (600, 330)], 105),
}

# Purchase orders that are part of connected scenarios: (facility, medicine, status, days until due, quantity).
DEMO_PURCHASE_ORDERS = [
    ("FAC-03", "MED-001", PurchaseOrderStatus.CONFIRMED, 2, 1200),
]


def _profile_cover(profile: str, rng: np.random.Generator) -> float:
    low_share = {"SHORTAGE_PRONE": 0.18, "SUPPLIER_DELAY": 0.2, "NORMAL": 0.04, "OUTBREAK": 0.05}.get(profile, 0.02)
    if rng.random() < low_share:
        return float(rng.uniform(1.5, 9))
    ranges = {
        "SHORTAGE_PRONE": (10, 35),
        "OVERSUPPLY": (70, 160),
        "NORMAL": (16, 60),
        "MATERNITY": (16, 50),
        "OUTBREAK": (18, 45),
        "SUPPLIER_DELAY": (10, 30),
        "DATA_GAPS": (20, 60),
        "REMOTE": (35, 90),
    }
    low, high = ranges[profile]
    return float(rng.uniform(low, high))


def _stocked(facility: FacilitySeed, medicine: MedicineSeed, rng: np.random.Generator) -> bool:
    draw = rng.random()  # always draw to keep the random stream stable
    if (facility.code, medicine.code) in DEMO_SERIES:
        return True
    if medicine.storage == StorageRequirement.REFRIGERATED and not facility.has_cold_chain:
        return False
    if facility.type in SMALL_FACILITY_TYPES:
        return not medicine.hospital_only and draw < 0.65
    if facility.type == FacilityType.SPECIALIST_HOSPITAL:
        return medicine.maternal or draw < 0.7
    if facility.type == FacilityType.REFERRAL_HOSPITAL:
        return True
    return draw < 0.88


def _demand_rate(facility: FacilitySeed, medicine: MedicineSeed, rng: np.random.Generator) -> float:
    rate = medicine.base_demand * facility.scale * float(rng.lognormal(0.0, 0.3))
    if medicine.maternal:
        rate *= 4.0 if facility.profile == "MATERNITY" else 0.7
    elif facility.profile == "MATERNITY":
        rate *= 0.6
    return max(0.2, rate)


def _history(
    facility: FacilitySeed, medicine: MedicineSeed, rate: float, rng: np.random.Generator, anchor: date
) -> np.ndarray:
    days = np.arange(HISTORY_DAYS)
    dates = [anchor - timedelta(days=HISTORY_DAYS - int(i)) for i in days]
    weekday = np.array([d.weekday() for d in dates])
    if facility.type in SMALL_FACILITY_TYPES:
        weekday_factor = np.where(weekday == 6, 0.35, np.where(weekday == 5, 0.7, 1.08))
    else:
        weekday_factor = np.where(weekday >= 5, 0.85, 1.06)
    trend = 1 + rng.normal(0, 0.08) * days / HISTORY_DAYS
    seasonal = 1 + (0.3 * np.sin(2 * np.pi * days / 120 + rng.uniform(-0.5, 0.5)) if medicine.seasonal else 0)
    lam = rate * weekday_factor * trend * seasonal

    if facility.profile == "OUTBREAK" and medicine.code in {"MED-005", "MED-006", "MED-033"}:
        lam[-6:] *= 3.2
    if rng.random() < 0.04:
        start = int(rng.integers(20, HISTORY_DAYS - 4))
        lam[start : start + int(rng.integers(2, 5))] *= rng.uniform(2.0, 3.0)

    noise = rng.gamma(8.0, 1 / 8.0, HISTORY_DAYS)
    values = rng.poisson(np.maximum(lam * noise, 0)).astype(float)

    if facility.profile == "DATA_GAPS" and rng.random() < 0.3:
        values[-14:-3] = np.nan
    elif rng.random() < 0.02:
        start = int(rng.integers(10, HISTORY_DAYS - 6))
        values[start : start + int(rng.integers(3, 6))] = np.nan
    return values


def _demo_history(spec: DemoSeries, rng: np.random.Generator) -> np.ndarray:
    lam = np.zeros(HISTORY_DAYS)
    for start, end, value in spec.rates:
        lam[start:end] = value
    values = rng.poisson(lam).astype(float)
    for back in spec.missing_days:
        values[HISTORY_DAYS - 1 - back] = np.nan
    return values


def _batch_no(facility_code: str, medicine_code: str, sequence: int) -> str:
    return f"{facility_code[-2:]}{medicine_code[-3:]}-{sequence:03d}"


def _bulk_load_consumption(db: Session, rows: list[dict]) -> None:
    """Load the demand history with PostgreSQL COPY (fast); other databases fall back to executemany."""
    if db.get_bind().dialect.name != "postgresql":
        db.execute(insert(ConsumptionRecord), rows)
        return
    db.flush()
    cursor = db.connection().connection.cursor()
    with cursor.copy("COPY consumption_records (facility_id, medicine_id, date, quantity, source) FROM STDIN") as copy:
        for row in rows:
            copy.write_row((row["facility_id"], row["medicine_id"], row["date"], row["quantity"], row["source"].value))


def reset_database(db: Session) -> None:
    tables = ", ".join(table.name for table in reversed(Base.metadata.sorted_tables))
    db.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    db.commit()


def seed_database(db: Session, *, seed: int, anchor: date, password_iterations: int | None = None) -> dict:
    rng = np.random.default_rng(seed)
    save_engine_parameters(db, EngineParameters(), None)
    set_simulation_date(db, anchor)

    roles = {}
    for code, (name, description, permissions) in DEFAULT_ROLES.items():
        role = Role(code=code, name=name, description=description, permissions=list(permissions))
        db.add(role)
        roles[code] = role

    entities = {}
    for spec in LEGAL_ENTITIES:
        entity = LegalEntity(
            name=spec.name, entity_type=spec.entity_type, jurisdiction=spec.jurisdiction, gstin=spec.gstin, tax_id=spec.tax_id
        )
        db.add(entity)
        entities[spec.key] = entity
    db.flush()

    facilities = {}
    for spec in FACILITIES:
        facility = Facility(
            code=spec.code,
            name=spec.name,
            type=spec.type,
            region=spec.region,
            address=spec.address,
            latitude=spec.latitude,
            longitude=spec.longitude,
            has_cold_chain=spec.has_cold_chain,
            legal_entity_id=entities[spec.entity].id,
            drug_licence_no=f"SIM-DL-{spec.code[-2:]}",
            district=f"{spec.region} District",
        )
        db.add(facility)
        facilities[spec.code] = facility

    suppliers = {}
    for spec in SUPPLIERS:
        supplier = Supplier(
            code=spec.code,
            name=spec.name,
            lead_time_days=spec.lead_time_days,
            lead_time_variability_days=spec.variability_days,
            on_time_rate=spec.on_time_rate,
        )
        db.add(supplier)
        suppliers[spec.code] = supplier

    medicines = {}
    for spec in MEDICINES:
        medicine = Medicine(
            code=spec.code,
            generic_name=spec.generic_name,
            strength=spec.strength,
            dosage_form=spec.dosage_form,
            unit=spec.unit,
            storage_requirement=spec.storage,
            therapeutic_class=spec.therapeutic_class,
            is_essential=True,
            unit_cost=Decimal(str(spec.unit_cost)),
        )
        db.add(medicine)
        medicines[spec.code] = medicine
    db.flush()

    password_hash = hash_password(DEMO_PASSWORD, iterations=password_iterations)
    users = {}
    for spec in USERS:
        user = User(
            name=spec.name,
            email=spec.email,
            password_hash=password_hash,
            role_id=roles[RoleCode(spec.role)].id,
            facility_id=facilities[spec.facility_code].id if spec.facility_code else None,
        )
        db.add(user)
        users[spec.email] = user
    db.flush()

    # --- Formulary, demand history, batches ---------------------------------------------------
    consumption_rows: list[dict] = []
    batch_specs: list[dict] = []
    series_rates: dict[tuple[str, str], float] = {}
    for facility_spec in FACILITIES:
        for medicine_spec in MEDICINES:
            if not _stocked(facility_spec, medicine_spec, rng):
                continue
            key = (facility_spec.code, medicine_spec.code)
            demo = DEMO_SERIES.get(key)
            facility = facilities[facility_spec.code]
            medicine = medicines[medicine_spec.code]
            is_small = facility_spec.type in SMALL_FACILITY_TYPES

            if demo:
                rate = demo.rates[-1][2]
                history = _demo_history(demo, rng)
                safety_stock = demo.safety_stock
            else:
                rate = _demand_rate(facility_spec, medicine_spec, rng)
                history = _history(facility_spec, medicine_spec, rate, rng, anchor)
                safety_stock = max(1, math.ceil(rate * (7 if is_small else 5)))
            series_rates[key] = rate

            db.add(
                StockPolicy(
                    facility_id=facility.id,
                    medicine_id=medicine.id,
                    safety_stock=safety_stock,
                    review_period_days=14 if is_small else 7,
                    supplier_id=suppliers[medicine_spec.supplier].id,
                )
            )
            for index, value in enumerate(history):
                if not np.isnan(value):
                    consumption_rows.append(
                        {
                            "facility_id": facility.id,
                            "medicine_id": medicine.id,
                            "date": anchor - timedelta(days=HISTORY_DAYS - index),
                            "quantity": int(value),
                            "source": ConsumptionSource.SEED,
                        }
                    )

            if demo:
                lots = demo.batches
            else:
                total = max(1, round(rate * _profile_cover(facility_spec.profile, rng)))
                count = int(rng.choice([1, 2, 3], p=[0.62, 0.3, 0.08]))
                shares = rng.dirichlet(np.ones(count)) if count > 1 else np.array([1.0])
                lots = []
                for position, share in enumerate(shares):
                    quantity = max(1, int(round(total * share)))
                    if facility_spec.profile == "OVERSUPPLY" and position == 0 and rng.random() < 0.55:
                        expires_in = int(rng.integers(20, 70))
                    elif rng.random() < 0.06:
                        expires_in = int(rng.integers(4, 56))
                    else:
                        expires_in = int(rng.integers(120, 720))
                    lots.append((quantity, expires_in))
            for sequence, (quantity, expires_in) in enumerate(lots, start=1):
                expiry = anchor + timedelta(days=expires_in)
                shelf_life = int(rng.integers(720, 1080))
                manufactured = min(expiry - timedelta(days=shelf_life), anchor - timedelta(days=60))
                batch_specs.append(
                    {
                        "facility": facility,
                        "medicine": medicine,
                        "batch_no": _batch_no(facility_spec.code, medicine_spec.code, sequence),
                        "manufacturing_date": manufactured,
                        "expiry_date": expiry,
                        "quantity": quantity,
                        "unit_cost": Decimal(str(round(medicine_spec.unit_cost * float(rng.uniform(0.95, 1.08)), 2))),
                        "received_date": max(manufactured + timedelta(days=30), anchor - timedelta(days=int(rng.integers(10, 200)))),
                        "reservation": demo.reservation if demo and sequence == 1 else None,
                    }
                )

    _bulk_load_consumption(db, consumption_rows)

    batches_by_key: dict[tuple[int, int], list[InventoryBatch]] = {}
    reservations = 0
    for spec in batch_specs:
        batch = InventoryBatch(
            facility_id=spec["facility"].id,
            medicine_id=spec["medicine"].id,
            batch_no=spec["batch_no"],
            manufacturing_date=spec["manufacturing_date"],
            expiry_date=spec["expiry_date"],
            quantity=spec["quantity"],
            unit_cost=spec["unit_cost"],
            received_date=spec["received_date"],
        )
        db.add(batch)
        batches_by_key.setdefault((batch.facility_id, batch.medicine_id), []).append(batch)
        spec["batch"] = batch
    db.flush()
    for spec in batch_specs:
        batch = spec["batch"]
        db.add(
            StockMovement(
                batch_id=batch.id,
                facility_id=batch.facility_id,
                medicine_id=batch.medicine_id,
                movement_type=MovementType.OPENING_BALANCE,
                quantity=batch.quantity,
                balance_after=batch.quantity,
                business_date=anchor,
                reason="Opening balance at simulation go-live",
            )
        )
        if spec["reservation"]:
            quantity, reason = spec["reservation"]
            db.add(
                StockReservation(
                    batch_id=batch.id,
                    facility_id=batch.facility_id,
                    medicine_id=batch.medicine_id,
                    quantity=quantity,
                    kind=ReservationKind.CLINICAL_ALLOCATION,
                    status=ReservationStatus.ACTIVE,
                    reason=reason,
                )
            )
            reservations += 1

    # --- Purchase orders ---------------------------------------------------------------------
    po_count = 0

    def add_order(facility: Facility, supplier: Supplier, status: PurchaseOrderStatus, order_date: date, expected: date, lines: list[tuple[Medicine, int]], notes: str = "") -> PurchaseOrder:
        nonlocal po_count
        po_count += 1
        order = PurchaseOrder(
            po_number=f"PO-{anchor.year}-{po_count:04d}",
            facility_id=facility.id,
            supplier_id=supplier.id,
            status=status,
            order_date=order_date,
            expected_date=expected,
            received_date=expected if status == PurchaseOrderStatus.RECEIVED else None,
            notes=notes,
            created_by=users["procurement@medflux.demo"].id,
        )
        for medicine, quantity in lines:
            order.items.append(
                PurchaseOrderItem(
                    medicine_id=medicine.id,
                    quantity=quantity,
                    received_quantity=quantity if status == PurchaseOrderStatus.RECEIVED else 0,
                    unit_cost=medicine.unit_cost,
                )
            )
        db.add(order)
        return order

    medicine_by_code = {spec.code: spec for spec in MEDICINES}
    for facility_code, medicine_code, status, due_in, quantity in DEMO_PURCHASE_ORDERS:
        medicine_spec = medicine_by_code[medicine_code]
        supplier = suppliers[medicine_spec.supplier]
        add_order(
            facilities[facility_code], supplier, status,
            anchor - timedelta(days=supplier.lead_time_days - due_in), anchor + timedelta(days=due_in),
            [(medicines[medicine_code], quantity)], "Scheduled replenishment",
        )

    stocked_keys = sorted(series_rates)
    plan = (
        [PurchaseOrderStatus.RECEIVED] * 22
        + [PurchaseOrderStatus.CONFIRMED] * 9
        + [PurchaseOrderStatus.SUBMITTED] * 5
        + ["OVERDUE"] * 6
        + [PurchaseOrderStatus.CANCELLED] * 4
        + [PurchaseOrderStatus.DRAFT] * 3
    )
    delay_facilities = [code for code, spec in ((f.code, f) for f in FACILITIES) if spec.profile == "SUPPLIER_DELAY"]
    for status in plan:
        if status == "OVERDUE":
            candidates = [k for k in stocked_keys if k[0] in delay_facilities or medicine_by_code[k[1]].supplier == "SUP-04"]
        else:
            candidates = [k for k in stocked_keys if k not in DEMO_SERIES]
        facility_code, medicine_code = candidates[int(rng.integers(len(candidates)))]
        medicine_spec = medicine_by_code[medicine_code]
        supplier = suppliers[medicine_spec.supplier]
        quantity = max(10, int(round(series_rates[(facility_code, medicine_code)] * rng.uniform(20, 45))))
        lines = [(medicines[medicine_code], quantity)]
        if status == PurchaseOrderStatus.RECEIVED:
            ordered = anchor - timedelta(days=int(rng.integers(30, 85)))
            add_order(facilities[facility_code], supplier, status, ordered, ordered + timedelta(days=supplier.lead_time_days), lines)
        elif status == "OVERDUE":
            late_by = int(rng.integers(3, 9))
            expected = anchor - timedelta(days=late_by)
            add_order(
                facilities[facility_code], supplier, PurchaseOrderStatus.CONFIRMED,
                expected - timedelta(days=supplier.lead_time_days), expected, lines,
                "Supplier reported dispatch delay",
            )
        elif status in (PurchaseOrderStatus.CONFIRMED, PurchaseOrderStatus.SUBMITTED):
            due_in = int(rng.integers(1, max(2, supplier.lead_time_days)))
            add_order(
                facilities[facility_code], supplier, status,
                anchor - timedelta(days=supplier.lead_time_days - due_in), anchor + timedelta(days=due_in), lines,
            )
        else:
            ordered = anchor - timedelta(days=int(rng.integers(2, 40)))
            add_order(facilities[facility_code], supplier, status, ordered, ordered + timedelta(days=supplier.lead_time_days), lines)
    db.flush()

    # --- Historical transfer decisions (terminal states, no stock effect) ----------------------
    entity_key = {spec.code: spec.entity for spec in FACILITIES}
    def historical_transfer(number: int, source: str, destination: str, medicine_code: str, quantity: int, status: TransferStatus, reason: str) -> None:
        medicine = medicines[medicine_code]
        donor_batches = batches_by_key.get((facilities[source].id, medicine.id))
        if not donor_batches or (facilities[destination].id, medicine.id) not in batches_by_key:
            return
        proposal = TransferProposal(
            proposal_no=f"TR-{anchor.year}-{number:04d}",
            source_facility_id=facilities[source].id,
            destination_facility_id=facilities[destination].id,
            medicine_id=medicine.id,
            mode=TransferMode.SHORTAGE,
            status=status,
            quantity=quantity,
            legality_mode=LegalityMode.SAME_ENTITY
            if entity_key[source] == entity_key[destination]
            else LegalityMode.CROSS_ENTITY_BLOCKED,
            transit_days=2,
            transport_cost=Decimal("95.00"),
            evidence={"note": "Historical decision imported with the simulated dataset."},
            created_by=users["coordinator@medflux.demo"].id,
            rejected_by=users["admin@medflux.demo"].id if status == TransferStatus.REJECTED else None,
            rejection_reason=reason if status == TransferStatus.REJECTED else None,
            cancelled_by=users["coordinator@medflux.demo"].id if status == TransferStatus.CANCELLED else None,
            notes=reason,
        )
        proposal.items.append(TransferItem(batch_id=donor_batches[0].id, quantity=quantity))
        db.add(proposal)

    historical_transfer(1, "FAC-03", "FAC-06", "MED-001", 120, TransferStatus.REJECTED, "Westgate received a direct supplier delivery the same week.")
    historical_transfer(2, "FAC-02", "FAC-08", "MED-020", 200, TransferStatus.REJECTED, "Donor stock earmarked for an outreach programme.")
    historical_transfer(3, "FAC-03", "FAC-09", "MED-011", 300, TransferStatus.CANCELLED, "Need resolved by local purchase.")

    # --- What-if scenario presets --------------------------------------------------------------
    for preset in _scenario_presets():
        facility_code, medicine_code, donor_code, name, description, parameters = preset
        if (facilities[facility_code].id, medicines[medicine_code].id) not in batches_by_key:
            continue
        db.add(
            SimulationScenario(
                name=name,
                description=description,
                facility_id=facilities[facility_code].id,
                medicine_id=medicines[medicine_code].id,
                donor_facility_id=facilities[donor_code].id if donor_code else None,
                parameters=parameters,
                is_preset=True,
            )
        )

    db.add(
        AuditLog(
            user_id=None,
            action="DATASET_SEEDED",
            entity_type="system",
            entity_id="seed",
            details={"seed": seed, "anchor_date": anchor.isoformat()},
        )
    )
    db.commit()
    return {
        "seed": seed,
        "anchor_date": anchor.isoformat(),
        "facilities": len(facilities),
        "medicines": len(medicines),
        "suppliers": len(suppliers),
        "formulary_series": len(series_rates),
        "inventory_batches": len(batch_specs),
        "consumption_records": len(consumption_rows),
        "purchase_orders": po_count,
        "clinical_reservations": reservations,
        "users": len(users),
        "legal_entities": len(entities),
    }


def _scenario_presets() -> list[tuple[str, str, str | None, str, str, dict]]:
    return [
        ("FAC-01", "MED-003", "FAC-02", "Ceftriaxone shortage at Harbourview", "Core scenario: critical shortage, donor with expiring surplus.", {}),
        ("FAC-01", "MED-003", "FAC-02", "Ceftriaxone demand surge (+50%)", "Harbourview demand rises 50% — does the Northfield surplus still cover it?", {"recipient_demand_multiplier": 1.5}),
        ("FAC-01", "MED-003", "FAC-02", "Northfield safety stock doubled", "Stricter donor policy reduces releasable surplus.", {"donor_safety_stock": 60}),
        ("FAC-01", "MED-003", "FAC-03", "Ceftriaxone from Eastbrook (infeasible donor)", "Eastbrook would fall below its own safety stock.", {}),
        ("FAC-01", "MED-003", "FAC-04", "Ceftriaxone from Lakeside (different legal entity)", "Lakeside is independently owned: the compliance check blocks routine rebalancing, however much stock it holds.", {}),
        ("FAC-01", "MED-003", "FAC-02", "Supplier lead time cut to 3 days", "Expedited procurement changes the best option.", {"supplier_lead_time_days": 3}),
        ("FAC-01", "MED-003", "FAC-02", "Northfield batch expires 25 days sooner", "Shorter shelf life limits the expiry-safe quantity.", {"donor_expiry_shift_days": -25}),
        ("FAC-01", "MED-003", "FAC-02", "Over-sized transfer request (400 vials)", "Requested quantity breaches donor and recipient constraints.", {"transfer_quantity": 400}),
        ("FAC-05", "MED-028", "FAC-02", "Oxytocin shortage at Hillcrest Maternity", "Refrigerated medicine; cold-chain constraints apply.", {}),
        ("FAC-05", "MED-028", "FAC-10", "Oxytocin from Valley Rural Clinic", "Drive time exceeds validated cold-box duration.", {}),
        ("FAC-05", "MED-028", "FAC-02", "Oxytocin with 6-day handling buffer", "Longer operational buffer before expiry.", {"handling_buffer_days": 6}),
        ("FAC-07", "MED-032", None, "ORS outbreak at Southbank", "Recent spike in diarrhoeal cases — auto-select donor.", {}),
        ("FAC-07", "MED-032", None, "ORS outbreak doubles again", "Demand doubles from current forecast.", {"recipient_demand_multiplier": 2.0}),
        ("FAC-03", "MED-001", None, "Amoxicillin with inbound PO", "Open purchase order arrives in two days.", {}),
        ("FAC-03", "MED-001", None, "Amoxicillin PO slips (lead time 20 days)", "What if the replacement order takes 20 days?", {"supplier_lead_time_days": 20}),
        ("FAC-09", "MED-016", None, "Metformin with missing records", "Data gaps reduce forecast confidence.", {}),
        ("FAC-03", "MED-003", None, "Eastbrook Ceftriaxone monitor case", "Medium risk with a clinical reservation.", {}),
        ("FAC-01", "MED-003", "FAC-02", "Harbourview stock count correction (10 vials)", "Physical count finds only 10 usable vials.", {"recipient_usable_stock": 10}),
        ("FAC-05", "MED-028", "FAC-02", "Oxytocin: Northfield stock halved", "Donor stock reduced to 400 ampoules.", {"donor_usable_stock": 400}),
        ("FAC-01", "MED-003", "FAC-02", "60-day horizon view", "Longer comparison horizon.", {"horizon_days": 60}),
    ]
