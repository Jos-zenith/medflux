"""Day-by-day FEFO inventory projection — the shared core of every intelligence module.

Given the lots a facility holds or expects (each with a quantity, an expiry date and the date it becomes
available) and a forecast daily demand, the projection simulates each day:

1. lots whose expiry date has been reached are written off (wasted);
2. inbound lots due that day are received;
3. demand is met First-Expiry-First-Out from the available lots; any shortfall is unmet demand.

Stock is usable on days strictly before its expiry date. Quantities are continuous (fractional demand).
The same function powers stockout prediction, expiry wastage, donor-safety and recipient-absorption
checks, procurement position and the what-if simulator, so all modules share one set of rules.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

EPSILON = 1e-9


@dataclass(frozen=True, slots=True)
class Lot:
    lot_id: str
    quantity: float
    expiry_date: date
    available_from: date
    kind: str = "ON_HAND"  # ON_HAND | INBOUND_PO | INBOUND_TRANSFER | PROPOSED_TRANSFER | SIMULATED_ORDER
    batch_id: int | None = None


@dataclass(slots=True)
class DayPoint:
    day: date
    opening: float
    received: float
    expired: float
    demand: float
    consumed: float
    unmet: float
    closing: float


@dataclass(slots=True)
class LotOutcome:
    lot_id: str
    kind: str
    batch_id: int | None
    quantity: float
    expiry_date: date
    available_from: date
    consumed: float = 0.0
    wasted: float = 0.0
    remaining_at_horizon: float = 0.0


@dataclass
class Projection:
    start: date
    horizon_days: int
    daily_demand: float
    points: list[DayPoint]
    lots: dict[str, LotOutcome]
    stockout_day: int | None
    stockout_opening: float
    unmet_by_day: list[float] = field(repr=False)
    closing_by_day: list[float] = field(repr=False)
    wasted_by_day: list[float] = field(repr=False)

    @property
    def stockout_date(self) -> date | None:
        return None if self.stockout_day is None else self.start + timedelta(days=self.stockout_day)

    @property
    def cover_days(self) -> float | None:
        """Days of demand covered before the first shortfall (fractional). None if none within horizon."""
        if self.stockout_day is None or self.daily_demand <= EPSILON:
            return None
        return self.stockout_day + self.stockout_opening / self.daily_demand

    def unmet_between(self, first_day: int, last_day_exclusive: int) -> float:
        first = max(0, first_day)
        last = min(len(self.unmet_by_day), last_day_exclusive)
        return sum(self.unmet_by_day[first:last]) if last > first else 0.0

    def wasted_between(self, first_day: int, last_day_exclusive: int) -> float:
        first = max(0, first_day)
        last = min(len(self.wasted_by_day), last_day_exclusive)
        return sum(self.wasted_by_day[first:last]) if last > first else 0.0

    def min_closing(self, first_day: int, last_day_exclusive: int) -> float:
        first = max(0, first_day)
        last = min(len(self.closing_by_day), last_day_exclusive)
        return min(self.closing_by_day[first:last]) if last > first else 0.0

    def closing_at(self, day_index: int) -> float:
        if not self.closing_by_day:
            return 0.0
        return self.closing_by_day[min(max(day_index, 0), len(self.closing_by_day) - 1)]

    @property
    def total_unmet(self) -> float:
        return sum(self.unmet_by_day)

    @property
    def total_wasted(self) -> float:
        return sum(outcome.wasted for outcome in self.lots.values())

    def wasted_for(self, kinds: set[str] | None = None) -> float:
        return sum(o.wasted for o in self.lots.values() if kinds is None or o.kind in kinds)


def project_inventory(
    lots: Sequence[Lot],
    daily_demand: float,
    start: date,
    horizon_days: int,
    *,
    record_points: bool = True,
) -> Projection:
    demand = max(0.0, float(daily_demand))
    ordered = sorted(lots, key=lambda lot: (lot.expiry_date, lot.available_from, lot.lot_id))
    count = len(ordered)
    remaining = [max(0.0, float(lot.quantity)) for lot in ordered]
    consumed = [0.0] * count
    wasted = [0.0] * count
    arrive_index = [(lot.available_from - start).days for lot in ordered]
    expire_index = [(lot.expiry_date - start).days for lot in ordered]
    arrived = [index <= 0 for index in arrive_index]

    points: list[DayPoint] = []
    unmet_by_day: list[float] = []
    closing_by_day: list[float] = []
    wasted_by_day: list[float] = []
    stockout_day: int | None = None
    stockout_opening = 0.0

    # Lots only change state on arrival or expiry days; other days are pure FEFO depletion.
    event_days = {0, *(i for i in arrive_index if i > 0), *(i for i in expire_index if i > 0)}
    on_hand = sum(remaining[k] for k in range(count) if arrived[k])
    total_remaining = sum(remaining)

    for t in range(horizon_days):
        received = 0.0
        expired_on_hand = 0.0
        wasted_today = 0.0
        if t in event_days:
            for k in range(count):
                if remaining[k] <= EPSILON:
                    continue
                if expire_index[k] <= t:
                    if arrived[k]:
                        expired_on_hand += remaining[k]
                        on_hand -= remaining[k]
                    wasted[k] += remaining[k]
                    wasted_today += remaining[k]
                    total_remaining -= remaining[k]
                    remaining[k] = 0.0
                elif not arrived[k] and arrive_index[k] <= t:
                    arrived[k] = True
                    received += remaining[k]
                    on_hand += remaining[k]

        opening = on_hand if on_hand > EPSILON else 0.0
        need = demand
        if need > 0.0 and opening > 0.0:
            for k in range(count):
                if not arrived[k] or remaining[k] <= EPSILON:
                    continue
                take = remaining[k] if remaining[k] < need else need
                remaining[k] -= take
                consumed[k] += take
                need -= take
                if need <= EPSILON:
                    need = 0.0
                    break
            served = demand - need
            on_hand -= served
            total_remaining -= served
        unmet = need if need > EPSILON else 0.0
        if unmet > 0.0 and stockout_day is None:
            stockout_day = t
            stockout_opening = opening
        closing = max(0.0, opening - (demand - unmet))

        unmet_by_day.append(unmet)
        closing_by_day.append(closing)
        wasted_by_day.append(wasted_today)
        if record_points:
            points.append(
                DayPoint(
                    day=start + timedelta(days=t),
                    opening=opening,
                    received=received,
                    expired=expired_on_hand,
                    demand=demand,
                    consumed=demand - unmet,
                    unmet=unmet,
                    closing=closing,
                )
            )

        # Once every lot is resolved nothing can change: fill the remaining days analytically.
        if total_remaining <= EPSILON and not any(value > EPSILON for value in remaining):
            rest = horizon_days - t - 1
            if rest > 0:
                if demand > 0.0 and stockout_day is None:
                    stockout_day = t + 1
                    stockout_opening = 0.0
                unmet_by_day.extend([demand] * rest)
                closing_by_day.extend([0.0] * rest)
                wasted_by_day.extend([0.0] * rest)
                if record_points:
                    for extra in range(1, rest + 1):
                        points.append(
                            DayPoint(start + timedelta(days=t + extra), 0.0, 0.0, 0.0, demand, 0.0, demand, 0.0)
                        )
            break

    outcomes = {
        lot.lot_id: LotOutcome(
            lot_id=lot.lot_id,
            kind=lot.kind,
            batch_id=lot.batch_id,
            quantity=float(lot.quantity),
            expiry_date=lot.expiry_date,
            available_from=lot.available_from,
            consumed=consumed[k],
            wasted=wasted[k],
            remaining_at_horizon=remaining[k],
        )
        for k, lot in enumerate(ordered)
    }
    return Projection(
        start=start,
        horizon_days=horizon_days,
        daily_demand=demand,
        points=points,
        lots=outcomes,
        stockout_day=stockout_day,
        stockout_opening=stockout_opening,
        unmet_by_day=unmet_by_day,
        closing_by_day=closing_by_day,
        wasted_by_day=wasted_by_day,
    )


def horizon_to_cover(lots: Sequence[Lot], start: date, minimum: int, maximum: int = 730) -> int:
    """Horizon long enough for every lot to either be consumed or reach its expiry date."""
    latest = max(((lot.expiry_date - start).days + 1 for lot in lots), default=minimum)
    return max(minimum, min(maximum, latest))
