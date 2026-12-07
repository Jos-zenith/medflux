"""What-if simulation service.

Simulations run on a deep copy of one medicine's network state (``engine.simulation.run_what_if``); the
only rows written are the saved scenario and its last result. Operational inventory, reservations,
recommendations and the stock ledger are never touched. The one destructive operation, ``reset_demo``,
rebuilds the whole simulated environment from the fixed seed and is restricted to ``simulation:reset``.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import BusinessRuleViolation, ConflictError, NotFoundError
from app.engine.simulation import SimulationOverrides, run_what_if
from app.models import Facility, Medicine, SimulationScenario, User
from app.services.audit import record_audit
from app.services.expiry_engine import load_state_with_demand


def evaluate(
    db: Session,
    *,
    facility_id: int,
    medicine_id: int,
    donor_facility_id: int | None,
    overrides: SimulationOverrides,
) -> dict:
    if donor_facility_id is not None and donor_facility_id == facility_id:
        raise BusinessRuleViolation("The donor must be a different facility from the recipient.")
    state, forecast_run = load_state_with_demand(db, medicine_ids={medicine_id})
    if medicine_id not in state.medicines:
        raise NotFoundError(f"Medicine {medicine_id} not found.")
    started = time.perf_counter()
    try:
        result = run_what_if(state, facility_id, medicine_id, donor_facility_id, overrides)
    except ValueError as exc:
        raise BusinessRuleViolation(str(exc)) from exc
    medicine = state.medicines[medicine_id]
    result["recipient_name"] = state.facilities[facility_id].name
    result["donor_name"] = state.facilities[result["donor_id"]].name if result["donor_id"] is not None else None
    result["medicine"] = {"id": medicine.id, "name": medicine.name, "unit": medicine.unit, "unit_cost": medicine.unit_cost}
    result["forecast_run_id"] = forecast_run.id
    result["duration_ms"] = int((time.perf_counter() - started) * 1000)
    result["note"] = "Simulation only: computed on a copy of the network state; no inventory was changed."
    return result


def _validate_references(db: Session, facility_id: int, medicine_id: int, donor_facility_id: int | None) -> None:
    if db.get(Facility, facility_id) is None:
        raise NotFoundError(f"Facility {facility_id} not found.")
    if db.get(Medicine, medicine_id) is None:
        raise NotFoundError(f"Medicine {medicine_id} not found.")
    if donor_facility_id is not None:
        if db.get(Facility, donor_facility_id) is None:
            raise NotFoundError(f"Facility {donor_facility_id} not found.")
        if donor_facility_id == facility_id:
            raise BusinessRuleViolation("The donor must be a different facility from the recipient.")


def list_scenarios(db: Session, *, limit: int = 100, offset: int = 0) -> tuple[list[SimulationScenario], int]:
    query = select(SimulationScenario)
    total = db.scalar(select(func.count()).select_from(SimulationScenario)) or 0
    rows = db.scalars(
        query.order_by(SimulationScenario.is_preset.desc(), SimulationScenario.id).limit(limit).offset(offset)
    )
    return list(rows), total


def get_scenario(db: Session, scenario_id: int) -> SimulationScenario:
    scenario = db.get(SimulationScenario, scenario_id)
    if scenario is None:
        raise NotFoundError(f"Scenario {scenario_id} not found.")
    return scenario


def create_scenario(
    db: Session,
    *,
    user: User,
    name: str,
    description: str,
    facility_id: int,
    medicine_id: int,
    donor_facility_id: int | None,
    overrides: SimulationOverrides,
) -> SimulationScenario:
    _validate_references(db, facility_id, medicine_id, donor_facility_id)
    scenario = SimulationScenario(
        name=name.strip(),
        description=description.strip(),
        facility_id=facility_id,
        medicine_id=medicine_id,
        donor_facility_id=donor_facility_id,
        parameters=overrides.model_dump(exclude_none=True),
        is_preset=False,
        created_by=user.id,
    )
    db.add(scenario)
    db.flush()
    record_audit(
        db, user_id=user.id, action="SCENARIO_CREATED", entity_type="simulation_scenario", entity_id=scenario.id,
        details={"name": scenario.name, "parameters": scenario.parameters},
    )
    return scenario


def update_scenario(
    db: Session,
    *,
    user: User,
    scenario_id: int,
    name: str | None = None,
    description: str | None = None,
    donor_facility_id: int | None = None,
    clear_donor: bool = False,
    overrides: SimulationOverrides | None = None,
) -> SimulationScenario:
    scenario = get_scenario(db, scenario_id)
    if scenario.is_preset:
        raise ConflictError("Preset scenarios are read-only; save a copy to change it.")
    if name is not None:
        scenario.name = name.strip()
    if description is not None:
        scenario.description = description.strip()
    if clear_donor:
        scenario.donor_facility_id = None
    elif donor_facility_id is not None:
        _validate_references(db, scenario.facility_id, scenario.medicine_id, donor_facility_id)
        scenario.donor_facility_id = donor_facility_id
    if overrides is not None:
        scenario.parameters = overrides.model_dump(exclude_none=True)
    scenario.last_result = None
    scenario.last_run_at = None
    db.flush()
    record_audit(
        db, user_id=user.id, action="SCENARIO_UPDATED", entity_type="simulation_scenario", entity_id=scenario.id,
        details={"parameters": scenario.parameters, "donor_facility_id": scenario.donor_facility_id},
    )
    return scenario


def delete_scenario(db: Session, *, user: User, scenario_id: int) -> None:
    scenario = get_scenario(db, scenario_id)
    if scenario.is_preset:
        raise ConflictError("Preset scenarios cannot be deleted.")
    record_audit(
        db, user_id=user.id, action="SCENARIO_DELETED", entity_type="simulation_scenario", entity_id=scenario.id,
        details={"name": scenario.name},
    )
    db.delete(scenario)
    db.flush()


def run_scenario(db: Session, *, user: User, scenario_id: int) -> tuple[SimulationScenario, dict]:
    scenario = get_scenario(db, scenario_id)
    overrides = SimulationOverrides.model_validate(scenario.parameters or {})
    result = evaluate(
        db,
        facility_id=scenario.facility_id,
        medicine_id=scenario.medicine_id,
        donor_facility_id=scenario.donor_facility_id,
        overrides=overrides,
    )
    scenario.last_result = result
    scenario.last_run_at = datetime.now(UTC)
    db.flush()
    record_audit(
        db, user_id=user.id, action="SIMULATION_RUN", entity_type="simulation_scenario", entity_id=scenario.id,
        details={"best_scenario": result["best_scenario"], "donor_id": result["donor_id"], "parameters": scenario.parameters},
    )
    return scenario, result


def reset_demo(db: Session, *, user: User) -> dict:
    """Rebuild the simulated environment from the fixed seed (all operational data is replaced)."""
    from app.seed.generator import reset_database, seed_database
    from app.services.forecasting import run_forecasts

    settings = get_settings()
    actor_email = user.email
    started = time.perf_counter()
    reset_database(db)
    summary = seed_database(db, seed=settings.seed, anchor=settings.simulation_anchor_date)
    run = run_forecasts(db, user_id=None, trigger="RESET")
    actor = db.scalar(select(User).where(User.email == actor_email))
    record_audit(
        db, user_id=actor.id if actor else None, action="SIMULATION_RESET", entity_type="system", entity_id=None,
        details={"seed": settings.seed, "anchor": settings.simulation_anchor_date.isoformat(), "forecast_run_id": run.id},
    )
    summary["forecast_run_id"] = run.id
    summary["risk_counts"] = run.summary["risk_counts"]
    summary["duration_seconds"] = round(time.perf_counter() - started, 2)
    return summary
