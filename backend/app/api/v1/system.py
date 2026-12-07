"""Dashboard, analytics, settings, health and system status."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import text

from app.api.deps import AuthUser, CurrentUser, DbSession, require
from app.core.config import get_settings
from app.core.permissions import SETTINGS_MANAGE
from app.schemas.workflow import EngineParametersUpdate, SettingsOut
from app.services import analytics
from app.services.audit import record_audit
from app.services.decision_intelligence import narration_status
from app.services.forecasting import run_forecasts
from app.services.settings_service import get_engine_parameters, get_simulation_date, save_engine_parameters

router = APIRouter(tags=["system"])


@router.get("/health", summary="Liveness and database connectivity (no authentication)")
def health(db: DbSession) -> dict[str, Any]:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}


@router.get("/system/status", summary="Simulation clock, data labelling and optional services")
def system_status(db: DbSession, _: AuthUser) -> dict[str, Any]:
    settings = get_settings()
    return {
        "app": settings.app_name,
        "environment": settings.environment,
        "simulation_date": get_simulation_date(db).isoformat(),
        "seed": settings.seed,
        "simulated_data": True,
        "data_notice": "All facilities, medicines, suppliers, stock and consumption are simulated. No patient data is stored.",
        "llm_narration": narration_status(),
    }


@router.get("/analytics/dashboard", summary="Dashboard KPIs, at-risk series, facility summary and activity")
def dashboard(db: DbSession, _: AuthUser) -> dict[str, Any]:
    return analytics.dashboard(db)


@router.get("/analytics/overview", summary="Trends: risk, consumption, expiry, transfers, procurement and accuracy")
def overview(db: DbSession, _: AuthUser) -> dict[str, Any]:
    return analytics.analytics(db)


@router.get("/settings", response_model=SettingsOut)
def read_settings(db: DbSession, _: AuthUser) -> SettingsOut:
    settings = get_settings()
    return SettingsOut(
        engine_parameters=get_engine_parameters(db),
        simulation_date=get_simulation_date(db),
        seed=settings.seed,
        environment=settings.environment,
        llm_narration=narration_status(),
    )


@router.put("/settings/engine-parameters", response_model=SettingsOut,
            summary="Update thresholds and engine parameters; forecasts are recalculated immediately")
def update_engine_parameters(
    body: EngineParametersUpdate, db: DbSession, current: Annotated[CurrentUser, Depends(require(SETTINGS_MANAGE))]
) -> SettingsOut:
    before = get_engine_parameters(db).model_dump(mode="json")
    save_engine_parameters(db, body.engine_parameters, current.id)
    after = body.engine_parameters.model_dump(mode="json")
    changed = {
        section: {key: {"from": before[section].get(key), "to": value} for key, value in values.items() if before[section].get(key) != value}
        for section, values in after.items()
    }
    record_audit(db, user_id=current.id, action="SETTINGS_UPDATED", entity_type="system_setting", entity_id="engine_parameters",
                 details={k: v for k, v in changed.items() if v})
    db.flush()
    run_forecasts(db, user_id=current.id, trigger="SETTINGS_UPDATED")
    db.commit()
    return read_settings(db, current)
