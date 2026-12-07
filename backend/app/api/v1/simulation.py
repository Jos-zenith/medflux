"""What-if simulator. Evaluations run on a copy of the network state and never change inventory."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, status

from app.api.deps import AuthUser, CurrentUser, DbSession, Paging, require
from app.api.serializers import scenario_out
from app.core.permissions import SIMULATION_RESET, SIMULATION_RUN
from app.schemas.common import Message, Page
from app.schemas.workflow import EvaluateRequest, ScenarioCreate, ScenarioOut, ScenarioUpdate
from app.services import simulation as service

router = APIRouter(tags=["simulation"])

Simulator = Annotated[CurrentUser, Depends(require(SIMULATION_RUN))]


@router.post("/simulation/evaluate", summary="Compare do nothing / redistribute / procure / combined for one series")
def evaluate(body: EvaluateRequest, db: DbSession, _: Simulator) -> dict[str, Any]:
    return service.evaluate(
        db, facility_id=body.facility_id, medicine_id=body.medicine_id, donor_facility_id=body.donor_facility_id,
        overrides=body.overrides,
    )


@router.get("/simulation/scenarios", response_model=Page[ScenarioOut])
def list_scenarios(db: DbSession, paging: Paging, _: AuthUser) -> Page[ScenarioOut]:
    rows, total = service.list_scenarios(db, limit=paging.limit, offset=paging.offset)
    return Page(items=[scenario_out(s) for s in rows], total=total, limit=paging.limit, offset=paging.offset)


@router.get("/simulation/scenarios/{scenario_id}", response_model=ScenarioOut)
def get_scenario(scenario_id: int, db: DbSession, _: AuthUser) -> ScenarioOut:
    return scenario_out(service.get_scenario(db, scenario_id), detail=True)


@router.post("/simulation/scenarios", response_model=ScenarioOut, status_code=status.HTTP_201_CREATED)
def create_scenario(body: ScenarioCreate, db: DbSession, current: Simulator) -> ScenarioOut:
    scenario = service.create_scenario(
        db, user=current.user, name=body.name, description=body.description, facility_id=body.facility_id,
        medicine_id=body.medicine_id, donor_facility_id=body.donor_facility_id, overrides=body.overrides,
    )
    db.commit()
    return scenario_out(scenario, detail=True)


@router.patch("/simulation/scenarios/{scenario_id}", response_model=ScenarioOut)
def update_scenario(scenario_id: int, body: ScenarioUpdate, db: DbSession, current: Simulator) -> ScenarioOut:
    scenario = service.update_scenario(
        db, user=current.user, scenario_id=scenario_id, name=body.name, description=body.description,
        donor_facility_id=body.donor_facility_id, clear_donor=body.clear_donor, overrides=body.overrides,
    )
    db.commit()
    return scenario_out(scenario, detail=True)


@router.delete("/simulation/scenarios/{scenario_id}", response_model=Message)
def delete_scenario(scenario_id: int, db: DbSession, current: Simulator) -> Message:
    service.delete_scenario(db, user=current.user, scenario_id=scenario_id)
    db.commit()
    return Message(message="Scenario deleted.")


@router.post("/simulation/scenarios/{scenario_id}/run", response_model=ScenarioOut,
             summary="Run a saved scenario and store its result")
def run_scenario(scenario_id: int, db: DbSession, current: Simulator) -> ScenarioOut:
    scenario, _result = service.run_scenario(db, user=current.user, scenario_id=scenario_id)
    db.commit()
    return scenario_out(scenario, detail=True)


@router.post("/simulation/reset", summary="Rebuild the simulated environment from the fixed seed (destructive)")
def reset(db: DbSession, current: Annotated[CurrentUser, Depends(require(SIMULATION_RESET))]) -> dict[str, Any]:
    summary = service.reset_demo(db, user=current.user)
    db.commit()
    return {"message": "Simulated environment rebuilt from the fixed seed.", "summary": summary}
