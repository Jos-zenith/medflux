"""Command-line entry points.

    python -m app.cli migrate          # apply Alembic migrations
    python -m app.cli seed             # reset the database and load the deterministic demo dataset
    python -m app.cli forecast         # run the forecasting engine once
    python -m app.cli pipeline         # forecast, then redistribution, then procurement (what the dashboard button runs)
"""

from __future__ import annotations

import argparse
import json
import time

from alembic import command
from alembic.config import Config

from app.core.config import get_settings
from app.core.database import get_session_factory


def migrate() -> None:
    config = Config("alembic.ini")
    command.upgrade(config, "head")


def seed(run_forecast: bool = True) -> dict:
    from app.seed.generator import reset_database, seed_database
    from app.services.forecasting import run_forecasts

    settings = get_settings()
    with get_session_factory()() as db:
        started = time.perf_counter()
        reset_database(db)
        summary = seed_database(db, seed=settings.seed, anchor=settings.simulation_anchor_date)
        summary["seed_seconds"] = round(time.perf_counter() - started, 2)
        if run_forecast:
            run = run_forecasts(db, user_id=None, trigger="SEED")
            db.commit()
            summary["forecast_run_id"] = run.id
            summary["forecast_ms"] = run.duration_ms
            summary["risk_counts"] = run.summary["risk_counts"]
    return summary


def forecast() -> dict:
    from app.services.forecasting import run_forecasts

    with get_session_factory()() as db:
        run = run_forecasts(db, user_id=None, trigger="CLI")
        db.commit()
        return {"run_id": run.id, "duration_ms": run.duration_ms, "summary": run.summary}


def pipeline() -> dict:
    """Forecast, redistribute, then size procurement: the closed loop, so a fresh seed opens with recommendations."""
    from app.services.forecasting import run_forecasts
    from app.services.procurement import run_procurement
    from app.services.redistribution import run_redistribution

    with get_session_factory()() as db:
        forecast_run = run_forecasts(db, user_id=None, trigger="CLI")
        db.commit()
        redistribution = run_redistribution(db, user_id=None)
        db.commit()
        procurement = run_procurement(db, user_id=None)
        db.commit()
        return {
            "forecast_run_id": forecast_run.id,
            "transfer_recommendations": redistribution.summary.get("recommendations"),
            "procurement_recommendations": procurement.summary.get("recommendations"),
        }


def main() -> None:
    parser = argparse.ArgumentParser(prog="medflux")
    parser.add_argument("command", choices=["migrate", "seed", "forecast", "pipeline"])
    args = parser.parse_args()
    if args.command == "migrate":
        migrate()
        print("migrations applied")
    elif args.command == "seed":
        print(json.dumps(seed(), indent=2, default=str))
    elif args.command == "pipeline":
        print(json.dumps(pipeline(), indent=2, default=str))
    else:
        print(json.dumps(forecast(), indent=2, default=str))


if __name__ == "__main__":
    main()
