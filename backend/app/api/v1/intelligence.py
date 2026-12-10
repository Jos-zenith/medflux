"""Forecasting (Module A), expiry (Module B), recommendations and decision briefs (Module E)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select

from app.api.deps import AuthUser, CurrentUser, DbSession, Paging, require
from app.api.serializers import brief_out, recommendation_out
from app.core.errors import NotFoundError, PermissionDenied
from app.core.permissions import INTELLIGENCE_RUN, PROCUREMENT_ORDER, PROCUREMENT_RUN, TRANSFER_CREATE
from app.models import ForecastRun, ForecastSnapshot
from app.models.enums import ExpiryRisk, Priority, RecommendationStatus, RecommendationType, RiskLevel
from app.schemas.common import Page, ReasonRequest
from app.schemas.workflow import BriefOut, BriefRequest, ForecastRunOut, RecommendationOut, RecommendationRunOut
from app.services import decision_intelligence, expiry_engine, recommendations
from app.services.forecasting import run_forecasts
from app.services.inventory_queries import latest_series, snapshot_detail
from app.services.procurement import run_procurement
from app.services.redistribution import run_redistribution

router = APIRouter(tags=["intelligence"])

Runner = Annotated[CurrentUser, Depends(require(INTELLIGENCE_RUN))]

ACCURACY_DEFINITIONS = {
    "MAE": "mean absolute error per series-day over the holdout (units/day)",
    "WAPE": "Σ|actual − forecast| ÷ Σ actual",
    "bias": "Σ(forecast − actual) ÷ Σ actual (positive = over-forecast)",
    "stockout_detection": "Would the method have flagged a stockout within the holdout, given usable stock at its start?",
}


def _latest_backtest(db) -> tuple[ForecastRun, dict]:
    run = db.scalar(select(ForecastRun).order_by(ForecastRun.id.desc()).limit(1))
    if run is None:
        raise NotFoundError("No forecast run yet.")
    backtest = (run.summary or {}).get("backtest")
    if backtest is None:
        raise NotFoundError(f"Forecast run {run.id} has no backtest.")
    return run, backtest


# --- Forecasts ------------------------------------------------------------------------------------


@router.post("/forecasts/run", response_model=ForecastRunOut, status_code=status.HTTP_201_CREATED,
             summary="Run demand forecasting and stockout prediction for every series")
def run_forecast(db: DbSession, current: Runner) -> ForecastRunOut:
    run = run_forecasts(db, user_id=current.id, trigger="MANUAL")
    db.commit()
    return ForecastRunOut.model_validate(run)


@router.get("/forecasts/runs", response_model=Page[ForecastRunOut])
def list_forecast_runs(db: DbSession, paging: Paging, _: AuthUser) -> Page[ForecastRunOut]:
    total = db.scalar(select(func.count()).select_from(ForecastRun)) or 0
    rows = db.scalars(select(ForecastRun).order_by(ForecastRun.id.desc()).limit(paging.limit).offset(paging.offset))
    return Page(items=[ForecastRunOut.model_validate(r) for r in rows], total=total, limit=paging.limit, offset=paging.offset)


@router.get("/forecasts/runs/{run_id}", summary="Forecast run with parameters and summary")
def get_forecast_run(run_id: int, db: DbSession, _: AuthUser) -> dict[str, Any]:
    run = db.get(ForecastRun, run_id)
    if run is None:
        raise NotFoundError(f"Forecast run {run_id} not found.")
    return {**ForecastRunOut.model_validate(run).model_dump(mode="json"), "parameters": run.parameters}


@router.get("/forecasts/accuracy", summary="Backtest accuracy of the forecasting methods (latest run)")
def forecast_accuracy(db: DbSession, _: AuthUser) -> dict[str, Any]:
    run = db.scalar(select(ForecastRun).order_by(ForecastRun.id.desc()).limit(1))
    if run is None:
        raise NotFoundError("No forecast run yet.")
    return {
        "forecast_run_id": run.id,
        "as_of": run.as_of_date.isoformat(),
        "backtest": (run.summary or {}).get("backtest"),
        "history_window": (run.summary or {}).get("history_window"),
        "definitions": ACCURACY_DEFINITIONS,
    }


@router.get("/backtest/summary", summary="Measured forecast accuracy: WAPE, bias and stockout precision/recall")
def backtest_summary(db: DbSession, _: AuthUser) -> dict[str, Any]:
    """The latest run's holdout backtest, shaped for display.

    Every figure is read from the stored backtest, never estimated. Accuracy is measured on the simulated
    consumption history, so it says how well each method predicts *this dataset*, not a real network; the
    per-series confidence badge is a separate, rule-based signal and is not this number.
    """
    run, backtest = _latest_backtest(db)
    production = next((m for m in backtest["methods"] if m["method"] == backtest["production_method"]), None)
    return {
        "forecast_run_id": run.id,
        "as_of": run.as_of_date.isoformat(),
        "holdout_days": backtest["holdout_days"],
        "production_method": backtest["production_method"],
        "best_method_by_wape": backtest["best_method_by_wape"],
        "production": production,
        "methods": backtest["methods"],
        "stockout_detection": backtest["stockout_detection"],
        "basis": (
            f"Each method is fitted on history before the last {backtest['holdout_days']} days and scored on those "
            "days of simulated consumption."
        ),
        "definitions": ACCURACY_DEFINITIONS,
        "simulated_data": True,
    }


# --- Stockout risk --------------------------------------------------------------------------------


@router.get("/stockout-risks", summary="Predicted stockouts from the latest forecast run")
def stockout_risks(
    db: DbSession,
    paging: Paging,
    _: AuthUser,
    risk: Annotated[list[RiskLevel] | None, Query()] = None,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    confidence: str | None = None,
    q: Annotated[str | None, Query(max_length=60)] = None,
    sort: Annotated[str, Query(pattern="^(risk|days|facility|medicine|cover)$")] = "risk",
) -> dict[str, Any]:
    rows, run = latest_series(db, facility_id=facility_id, medicine_id=medicine_id, risk=risk, confidence=confidence, q=q, sort=sort)
    counts = {level.value: 0 for level in RiskLevel}
    for row in latest_series(db, facility_id=facility_id, medicine_id=medicine_id)[0]:
        counts[row["risk_level"]] += 1
    return {
        "items": rows[paging.offset : paging.offset + paging.limit],
        "total": len(rows),
        "limit": paging.limit,
        "offset": paging.offset,
        "risk_counts": counts,
        "forecast_run_id": run.id,
        "as_of": run.as_of_date.isoformat(),
        "thresholds": (run.parameters or {}).get("risk"),
        "simulated_data": True,
    }


@router.get("/stockout-risks/{snapshot_id}", summary="Full calculation, data quality, trajectory and risk history")
def stockout_risk_detail(snapshot_id: int, db: DbSession, _: AuthUser) -> dict[str, Any]:
    snapshot = db.get(ForecastSnapshot, snapshot_id)
    if snapshot is None:
        raise NotFoundError(f"Forecast snapshot {snapshot_id} not found.")
    detail = snapshot_detail(db, snapshot)
    latest = db.scalar(select(func.max(ForecastRun.id)))
    detail["is_latest"] = snapshot.run_id == latest
    detail["simulated_data"] = True
    return detail


# --- Expiry ---------------------------------------------------------------------------------------


@router.get("/expiry/overview", summary="Network expiry exposure by status and facility")
def expiry_overview(db: DbSession, _: AuthUser) -> dict[str, Any]:
    return {**expiry_engine.overview(db), "simulated_data": True}


@router.get("/expiry/batches", summary="Batches at expiry risk with FEFO expected consumption and surplus")
def expiry_batches(
    db: DbSession,
    paging: Paging,
    _: AuthUser,
    facility_id: int | None = None,
    status_filter: Annotated[list[ExpiryRisk] | None, Query(alias="status")] = None,
    include_normal: bool = False,
) -> dict[str, Any]:
    assessments, state = expiry_engine.at_risk(db, include_normal=include_normal, facility_id=facility_id)
    if status_filter:
        assessments = [a for a in assessments if a.status in status_filter]
    page = assessments[paging.offset : paging.offset + paging.limit]
    return {
        "items": [
            {
                **a.to_dict(),
                "facility_name": state.facilities[a.facility_id].name,
                "medicine_name": state.medicines[a.medicine_id].name,
                "unit": state.medicines[a.medicine_id].unit,
                "usable": max(0, a.quantity - a.reserved_clinical - a.committed_transfer) if a.status != ExpiryRisk.EXPIRED else 0,
            }
            for a in page
        ],
        "total": len(assessments),
        "limit": paging.limit,
        "offset": paging.offset,
        "as_of": state.as_of.isoformat(),
        "thresholds": state.params.expiry.model_dump(),
        "simulated_data": True,
    }


@router.get("/expiry/batches/{batch_id}", summary="Expiry analysis for one batch, with eligible recipients")
def expiry_batch(batch_id: int, db: DbSession, _: AuthUser) -> dict[str, Any]:
    return {**expiry_engine.batch_detail(db, batch_id), "simulated_data": True}


# --- Recommendations (both engines) ---------------------------------------------------------------


@router.get("/recommendations", response_model=Page[RecommendationOut])
def list_recommendations(
    db: DbSession,
    paging: Paging,
    _: AuthUser,
    type: RecommendationType | None = None,  # noqa: A002 - public query parameter name
    status_filter: Annotated[RecommendationStatus | None, Query(alias="status")] = RecommendationStatus.OPEN,
    priority: Priority | None = None,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    mode: str | None = None,
) -> Page[RecommendationOut]:
    rows, total = recommendations.list_recommendations(
        db, rec_type=type, status=status_filter, priority=priority, facility_id=facility_id, medicine_id=medicine_id,
        mode=mode, limit=paging.limit, offset=paging.offset,
    )
    return Page(items=[recommendation_out(r) for r in rows], total=total, limit=paging.limit, offset=paging.offset)


@router.get("/recommendations/{recommendation_id}", response_model=RecommendationOut, summary="Recommendation with full evidence")
def get_recommendation(recommendation_id: int, db: DbSession, _: AuthUser) -> RecommendationOut:
    return recommendation_out(recommendations.get_recommendation(db, recommendation_id), detail=True)


@router.post("/recommendations/{recommendation_id}/dismiss", response_model=RecommendationOut)
def dismiss_recommendation(recommendation_id: int, body: ReasonRequest, db: DbSession, current: AuthUser) -> RecommendationOut:
    rec = recommendations.get_recommendation(db, recommendation_id)
    needed = TRANSFER_CREATE if rec.type == RecommendationType.TRANSFER else PROCUREMENT_ORDER
    if not current.has(needed):
        raise PermissionDenied(f"Dismissing this recommendation requires {needed}.", {"missing": [needed]})
    rec = recommendations.dismiss_recommendation(db, recommendation_id=recommendation_id, user_id=current.id, reason=body.reason)
    db.commit()
    return recommendation_out(rec, detail=True)


@router.post("/pipeline/run", status_code=status.HTTP_201_CREATED,
             summary="Forecast → redistribution → procurement in one closed loop")
def run_pipeline(db: DbSession, current: Runner) -> dict[str, Any]:
    forecast = run_forecasts(db, user_id=current.id, trigger="PIPELINE")
    db.commit()
    redistribution = run_redistribution(db, user_id=current.id)
    db.commit()
    procurement = None
    if current.has(PROCUREMENT_RUN):
        procurement = run_procurement(db, user_id=current.id)
        db.commit()
    return {
        "forecast_run": ForecastRunOut.model_validate(forecast).model_dump(mode="json"),
        "redistribution_run": RecommendationRunOut.model_validate(redistribution).model_dump(mode="json"),
        "procurement_run": RecommendationRunOut.model_validate(procurement).model_dump(mode="json") if procurement else None,
        "procurement_skipped_reason": None if procurement else f"Requires {PROCUREMENT_RUN}.",
    }


# --- Decision briefs ------------------------------------------------------------------------------


@router.get("/decisions/narration", summary="Whether optional LLM narration is enabled")
def narration_status(_: AuthUser) -> dict[str, Any]:
    return decision_intelligence.narration_status()


@router.post("/decisions/briefs", response_model=BriefOut, status_code=status.HTTP_201_CREATED,
             summary="Generate an evidence-backed decision brief")
def generate_brief(body: BriefRequest, db: DbSession, current: Runner) -> BriefOut:
    brief = decision_intelligence.generate_brief(
        db, user=current.user, facility_id=body.facility_id, medicine_id=body.medicine_id,
        recommendation_id=body.recommendation_id, narrate=body.narrate,
    )
    db.commit()
    return brief_out(brief, detail=True)


@router.get("/decisions/briefs", response_model=Page[BriefOut])
def list_briefs(
    db: DbSession,
    paging: Paging,
    _: AuthUser,
    facility_id: int | None = None,
    medicine_id: int | None = None,
    recommendation_id: int | None = None,
) -> Page[BriefOut]:
    rows, total = decision_intelligence.list_briefs(
        db,
        facility_id=facility_id,
        medicine_id=medicine_id,
        recommendation_id=recommendation_id,
        limit=paging.limit,
        offset=paging.offset,
    )
    return Page(items=[brief_out(b) for b in rows], total=total, limit=paging.limit, offset=paging.offset)


@router.get("/decisions/briefs/{brief_id}", response_model=BriefOut)
def get_brief(brief_id: int, db: DbSession, _: AuthUser) -> BriefOut:
    return brief_out(decision_intelligence.get_brief(db, brief_id), detail=True)
