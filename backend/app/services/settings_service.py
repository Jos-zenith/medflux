"""Persisted engine parameters and the simulation clock."""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.engine.params import EngineParameters
from app.models import SystemSetting

ENGINE_PARAMETERS_KEY = "engine_parameters"
SIMULATION_DATE_KEY = "simulation_date"


def get_engine_parameters(db: Session) -> EngineParameters:
    row = db.get(SystemSetting, ENGINE_PARAMETERS_KEY)
    return EngineParameters.model_validate(row.value) if row else EngineParameters()


def save_engine_parameters(db: Session, params: EngineParameters, user_id: int | None) -> EngineParameters:
    row = db.get(SystemSetting, ENGINE_PARAMETERS_KEY)
    value = params.model_dump(mode="json")
    if row is None:
        db.add(SystemSetting(key=ENGINE_PARAMETERS_KEY, value=value, updated_by=user_id))
    else:
        row.value = value
        row.updated_by = user_id
    return params


def get_simulation_date(db: Session) -> date:
    """The simulated 'today'. Fixed per dataset so results are reproducible."""
    row = db.get(SystemSetting, SIMULATION_DATE_KEY)
    return date.fromisoformat(row.value) if row else get_settings().simulation_anchor_date


def set_simulation_date(db: Session, value: date, user_id: int | None = None) -> None:
    row = db.get(SystemSetting, SIMULATION_DATE_KEY)
    if row is None:
        db.add(SystemSetting(key=SIMULATION_DATE_KEY, value=value.isoformat(), updated_by=user_id))
    else:
        row.value = value.isoformat()
        row.updated_by = user_id
