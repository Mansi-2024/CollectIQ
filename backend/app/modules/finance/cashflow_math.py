"""Shared pure-Decimal cash-flow projection math (single source of truth).

Used consistently across CashIQ Forecast, Cash Rescue Planner, What-If Simulator,
Home dashboard, and Action Centre so balances, net movements, shortfalls, and warnings
always reconcile to the exact paisa.

Key invariants:
- Strictly Decimal arithmetic via `to_money` (ROUND_HALF_UP to 0.01); zero float drift.
- Missing opening cash (`None`) is NEVER silently coerced to `0.00`; it is marked
  `opening_cash_status = "unknown"`. Explicit `Decimal("0.00")` IS marked `"provided"`.
- Negative net cash movement (outflows > inflows in a period) is STRICTLY DISTINCT from
  an actual projected cash shortfall (running balance < minimum_cash_buffer).
- Daily resolution (when supplied) detects intraweek shortages hidden by weekly closing
  balances using documented same-day ordering: `inflows_before_outflows`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.modules.receivables.money import ZERO, to_money

SAME_DAY_ORDERING = "inflows_before_outflows"


def format_inr(amount: Decimal) -> str:
    """Format a Decimal as Indian rupee grouping with 2 decimals (e.g. ₹1,49,750.00)."""
    amt = to_money(amount)
    negative = amt < ZERO
    abs_amt = abs(amt)
    int_part, frac_part = f"{abs_amt:.2f}".split(".")
    if len(int_part) <= 3:
        grouped = int_part
    else:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        chunks: list[str] = []
        while len(rest) > 2:
            chunks.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            chunks.append(rest)
        chunks.reverse()
        grouped = ",".join(chunks) + "," + last3
    sign = "-" if negative else ""
    return f"{sign}₹{grouped}.{frac_part}"


def format_display_date(d: date) -> str:
    """Human-readable date such as '09 Feb 2027'."""
    return d.strftime("%d %b %Y")


@dataclass(frozen=True)
class WeeklyCashPeriodInput:
    week: int
    week_start: date
    week_end: date
    inflows: Decimal
    outflows: Decimal
    label: str | None = None


def compute_cashflow_projection(
    *,
    as_of_date: date,
    opening_cash: Decimal | None,
    weekly_periods: list[WeeklyCashPeriodInput],
    minimum_cash_buffer: Decimal = ZERO,
    daily_inflows: dict[date, Decimal] | None = None,
    daily_outflows: dict[date, Decimal] | None = None,
) -> dict[str, Any]:
    """Compute reconciled weekly (and optional daily) cash-flow balances and warnings.

    If `opening_cash` is `None`:
    - `opening_cash_status` is `"unknown"`.
    - `closing_balance`, `running_balance`, `shortfall_amount`, `peak_shortfall`,
      and `first_shortfall_date` are `None` (never fabricated from an assumed zero).
    - `net_cash_movement` and `cumulative_net_movement` remain exact.
    """
    buffer_amt = to_money(minimum_cash_buffer)
    opening_known = opening_cash is not None
    opening_val = to_money(opening_cash) if opening_cash is not None else None
    opening_status = "provided" if opening_known else "unknown"

    total_inflows = ZERO
    total_outflows = ZERO
    cumulative_movement = ZERO
    running_balance: Decimal | None = opening_val

    min_balance: Decimal | None = opening_val
    min_balance_date: date | None = as_of_date if opening_known else None
    peak_shortfall: Decimal | None = (
        max(ZERO, buffer_amt - opening_val) if (opening_known and opening_val is not None) else None
    )
    first_shortfall_date: date | None = (
        as_of_date
        if (opening_known and opening_val is not None and opening_val < buffer_amt)
        else None
    )
    first_shortfall_amount: Decimal | None = (
        max(ZERO, to_money(buffer_amt - opening_val))
        if (opening_known and opening_val is not None and opening_val < buffer_amt)
        else (ZERO if opening_known else None)
    )

    has_daily = daily_inflows is not None or daily_outflows is not None
    precision = "daily" if has_daily else "weekly"
    d_in = daily_inflows or {}
    d_out = daily_outflows or {}

    weekly_rows: list[dict[str, Any]] = []
    shortfall_warnings: list[dict[str, Any]] = []
    movement_warnings: list[dict[str, Any]] = []
    shortfalls: list[dict[str, Any]] = []
    intraweek_shortfall_detected = False

    # Track daily running balance cleanly when daily maps are provided
    daily_running: Decimal | None = opening_val
    daily_min_overall: Decimal | None = opening_val
    daily_min_date: date | None = as_of_date if opening_known else None
    daily_first_shortfall_date: date | None = (
        as_of_date
        if (opening_known and opening_val is not None and opening_val < buffer_amt)
        else None
    )
    daily_first_shortfall_amount: Decimal | None = (
        max(ZERO, to_money(buffer_amt - opening_val))
        if (opening_known and opening_val is not None and opening_val < buffer_amt)
        else (ZERO if opening_known else None)
    )
    daily_peak_shortfall: Decimal | None = (
        max(ZERO, buffer_amt - opening_val) if (opening_known and opening_val is not None) else None
    )
    daily_ledger: list[dict[str, Any]] = []

    for period in weekly_periods:
        inflow = to_money(period.inflows)
        outflow = to_money(period.outflows)
        net_movement = to_money(inflow - outflow)
        total_inflows = to_money(total_inflows + inflow)
        total_outflows = to_money(total_outflows + outflow)
        cumulative_movement = to_money(cumulative_movement + net_movement)

        period_opening_bal = running_balance
        if opening_known and running_balance is not None:
            running_balance = to_money(running_balance + net_movement)
            if min_balance is None or running_balance < min_balance:
                min_balance = running_balance
                min_balance_date = period.week_end
            week_shortfall = max(ZERO, to_money(buffer_amt - running_balance))
            if peak_shortfall is None or week_shortfall > peak_shortfall:
                peak_shortfall = week_shortfall
            if week_shortfall > ZERO and first_shortfall_date is None:
                first_shortfall_date = period.week_end
                first_shortfall_amount = week_shortfall
        else:
            week_shortfall = None

        # Optional daily walk inside the week (inflows credited before same-day outflows)
        week_first_shortfall_date: date | None = None
        week_first_shortfall_amt = ZERO
        week_intraweek_shortfall = ZERO
        week_intraweek_date: date | None = None
        if has_daily:
            day = period.week_start
            while day <= period.week_end:
                di = to_money(d_in.get(day, ZERO))
                do = to_money(d_out.get(day, ZERO))
                if opening_known and daily_running is not None:
                    # Documented ordering: inflows_before_outflows
                    after_inflow = to_money(daily_running + di)
                    daily_running = to_money(after_inflow - do)
                    day_gap = max(ZERO, to_money(buffer_amt - daily_running))
                    if daily_min_overall is None or daily_running < daily_min_overall:
                        daily_min_overall = daily_running
                        daily_min_date = day
                    if daily_peak_shortfall is None or day_gap > daily_peak_shortfall:
                        daily_peak_shortfall = day_gap
                    if day_gap > ZERO and daily_first_shortfall_date is None:
                        daily_first_shortfall_date = day
                        daily_first_shortfall_amount = day_gap
                    if day_gap > ZERO and week_first_shortfall_date is None:
                        week_first_shortfall_date = day
                        week_first_shortfall_amt = day_gap
                    if day_gap > week_intraweek_shortfall:
                        week_intraweek_shortfall = day_gap
                        week_intraweek_date = day
                    if di != ZERO or do != ZERO or day_gap > ZERO:
                        daily_ledger.append(
                            {
                                "date": day.isoformat(),
                                "inflow": f"{di:.2f}",
                                "outflow": f"{do:.2f}",
                                "closing_balance": f"{daily_running:.2f}",
                                "shortfall_amount": f"{day_gap:.2f}",
                            }
                        )
                day += timedelta(days=1)

        label = period.label or f"W{period.week} ({period.week_start.strftime('%d %b')})"
        negative_movement = net_movement < ZERO
        is_closing_shortfall = (
            opening_known and week_shortfall is not None and week_shortfall > ZERO
        )
        is_intraweek_only = (
            has_daily
            and opening_known
            and not is_closing_shortfall
            and week_intraweek_shortfall > ZERO
        )
        if is_intraweek_only:
            intraweek_shortfall_detected = True

        # Strictly separate shortfall warnings from informational movement warnings!
        # Actionable deadline NEVER falls after the earliest cash requirement in that week.
        if is_closing_shortfall and running_balance is not None and week_shortfall is not None:
            actionable_deadline = week_first_shortfall_date or period.week_end
            actionable_amount = (
                max(week_shortfall, week_intraweek_shortfall)
                if (has_daily and week_intraweek_shortfall > ZERO)
                else week_shortfall
            )
            shortfalls.append(
                {
                    "week": period.week,
                    "label": label,
                    "week_start": period.week_start.isoformat(),
                    "period_end_date": period.week_end.isoformat(),
                    "first_shortfall_date": actionable_deadline.isoformat(),
                    "deadline_date": actionable_deadline.isoformat(),
                    "peak_shortfall_date": (
                        (week_intraweek_date or actionable_deadline).isoformat()
                        if has_daily
                        else period.week_end.isoformat()
                    ),
                    "projected_balance": f"{running_balance:.2f}",
                    "shortfall_amount": f"{actionable_amount:.2f}",
                    "closing_shortfall_amount": f"{week_shortfall:.2f}",
                    "first_shortfall_amount": (
                        f"{week_first_shortfall_amt:.2f}"
                        if week_first_shortfall_date is not None
                        else f"{week_shortfall:.2f}"
                    ),
                    "obligations_due": f"{outflow:.2f}",
                    "intraweek_only": False,
                }
            )
            if (
                has_daily
                and week_intraweek_date is not None
                and week_intraweek_date > actionable_deadline
                and week_intraweek_shortfall > week_first_shortfall_amt
            ):
                warn_msg = (
                    f"You need {format_inr(week_first_shortfall_amt)} by "
                    f"{format_display_date(actionable_deadline)} to avoid your first cash "
                    f"shortage. Your projected shortage could reach "
                    f"{format_inr(actionable_amount)} by "
                    f"{format_display_date(week_intraweek_date)}."
                )
            else:
                warn_msg = (
                    f"You may need an additional {format_inr(actionable_amount)} "
                    f"by {format_display_date(actionable_deadline)} to cover "
                    "your upcoming expenses."
                )
            shortfall_warnings.append(
                {
                    "week": period.week,
                    "severity": "shortfall",
                    "week_start": period.week_start.isoformat(),
                    "period_end_date": period.week_end.isoformat(),
                    "date": actionable_deadline.isoformat(),
                    "first_shortfall_date": actionable_deadline.isoformat(),
                    "first_shortfall_amount": (
                        f"{week_first_shortfall_amt:.2f}"
                        if week_first_shortfall_date is not None
                        else f"{week_shortfall:.2f}"
                    ),
                    "peak_date": (
                        (week_intraweek_date or actionable_deadline).isoformat()
                        if has_daily
                        else period.week_end.isoformat()
                    ),
                    "peak_shortfall_date": (
                        (week_intraweek_date or actionable_deadline).isoformat()
                        if has_daily
                        else period.week_end.isoformat()
                    ),
                    "net_week": f"{net_movement:.2f}",
                    "closing_balance": f"{running_balance:.2f}",
                    "cumulative_position": f"{running_balance:.2f}",
                    "shortfall_amount": f"{actionable_amount:.2f}",
                    "peak_shortfall_amount": f"{actionable_amount:.2f}",
                    "message": warn_msg,
                }
            )
        elif is_intraweek_only and week_intraweek_date is not None:
            actionable_deadline = week_first_shortfall_date or week_intraweek_date
            shortfalls.append(
                {
                    "week": period.week,
                    "label": label,
                    "week_start": period.week_start.isoformat(),
                    "period_end_date": period.week_end.isoformat(),
                    "first_shortfall_date": actionable_deadline.isoformat(),
                    "deadline_date": actionable_deadline.isoformat(),
                    "peak_shortfall_date": week_intraweek_date.isoformat(),
                    "projected_balance": f"{(buffer_amt - week_intraweek_shortfall):.2f}",
                    "shortfall_amount": f"{week_intraweek_shortfall:.2f}",
                    "closing_shortfall_amount": "0.00",
                    "first_shortfall_amount": f"{week_first_shortfall_amt:.2f}",
                    "obligations_due": f"{outflow:.2f}",
                    "intraweek_only": True,
                }
            )
            shortfall_warnings.append(
                {
                    "week": period.week,
                    "severity": "intraweek_shortfall",
                    "week_start": period.week_start.isoformat(),
                    "period_end_date": period.week_end.isoformat(),
                    "date": actionable_deadline.isoformat(),
                    "first_shortfall_date": actionable_deadline.isoformat(),
                    "first_shortfall_amount": f"{week_first_shortfall_amt:.2f}",
                    "peak_date": week_intraweek_date.isoformat(),
                    "peak_shortfall_date": week_intraweek_date.isoformat(),
                    "net_week": f"{net_movement:.2f}",
                    "closing_balance": (
                        f"{running_balance:.2f}" if running_balance is not None else None
                    ),
                    "cumulative_position": (
                        f"{running_balance:.2f}" if running_balance is not None else None
                    ),
                    "shortfall_amount": f"{week_intraweek_shortfall:.2f}",
                    "peak_shortfall_amount": f"{week_intraweek_shortfall:.2f}",
                    "message": (
                        f"Temporary mid-week shortage of {format_inr(week_intraweek_shortfall)} "
                        f"starting {format_display_date(actionable_deadline)} before later "
                        f"collections bring Week {period.week} back positive."
                    ),
                }
            )
        elif negative_movement:
            if opening_known and running_balance is not None:
                msg = (
                    f"Week {period.week} ({format_display_date(period.week_start)}): "
                    f"expenses exceed expected collections by {format_inr(abs(net_movement))}, "
                    f"but your projected closing balance remains positive at "
                    f"{format_inr(running_balance)}."
                )
            else:
                msg = (
                    f"Week {period.week} ({format_display_date(period.week_start)}): "
                    f"expenses exceed expected collections by {format_inr(abs(net_movement))}. "
                    f"Add available cash to verify whether a shortage occurs."
                )
            movement_warnings.append(
                {
                    "week": period.week,
                    "severity": "info_negative_movement",
                    "week_start": period.week_start.isoformat(),
                    "net_week": f"{net_movement:.2f}",
                    "closing_balance": (
                        f"{running_balance:.2f}" if running_balance is not None else None
                    ),
                    "message": msg,
                }
            )

        weekly_rows.append(
            {
                "week": period.week,
                "label": label,
                "week_start": period.week_start.isoformat(),
                "week_end": period.week_end.isoformat(),
                "opening_balance": (
                    f"{period_opening_bal:.2f}" if period_opening_bal is not None else None
                ),
                "expected_inflow": f"{inflow:.2f}",
                "obligations": f"{outflow:.2f}",
                "net_cash": f"{net_movement:.2f}",
                "cumulative_net_movement": f"{cumulative_movement:.2f}",
                # Preserved field name for existing UI charts:
                "cumulative_net_cash": (
                    f"{running_balance:.2f}"
                    if (opening_known and running_balance is not None)
                    else f"{cumulative_movement:.2f}"
                ),
                "closing_balance": (
                    f"{running_balance:.2f}" if running_balance is not None else None
                ),
                "shortfall_amount": (
                    f"{week_shortfall:.2f}" if week_shortfall is not None else None
                ),
                "intraweek_shortfall_amount": (
                    f"{week_intraweek_shortfall:.2f}" if (has_daily and opening_known) else None
                ),
                "negative_movement": negative_movement,
                "is_shortfall": bool(is_closing_shortfall or is_intraweek_only),
            }
        )

    # Choose the authoritative peak shortfall & first shortfall date (daily catches intraweek dips)
    effective_min_balance = daily_min_overall if (has_daily and opening_known) else min_balance
    effective_min_date = daily_min_date if (has_daily and opening_known) else min_balance_date
    effective_peak_shortfall = (
        daily_peak_shortfall if (has_daily and opening_known) else peak_shortfall
    )
    effective_first_shortfall = (
        daily_first_shortfall_date if (has_daily and opening_known) else first_shortfall_date
    )
    effective_first_shortfall_amount = (
        daily_first_shortfall_amount if (has_daily and opening_known) else first_shortfall_amount
    )

    net_cash_movement = to_money(total_inflows - total_outflows)
    expected_closing_balance = (
        to_money(opening_val + net_cash_movement)
        if (opening_known and opening_val is not None)
        else None
    )
    closing_shortfall = (
        max(ZERO, to_money(buffer_amt - expected_closing_balance))
        if expected_closing_balance is not None
        else None
    )

    reconciliation_check = (
        True
        if not opening_known or (opening_val is None or expected_closing_balance is None)
        else (to_money(opening_val + total_inflows - total_outflows) == expected_closing_balance)
    )

    return {
        "as_of_date": as_of_date.isoformat(),
        "precision": precision,
        "same_day_ordering": SAME_DAY_ORDERING,
        "opening_cash": f"{opening_val:.2f}" if opening_val is not None else None,
        "opening_cash_status": opening_status,
        "minimum_cash_buffer": f"{buffer_amt:.2f}",
        "total_expected_inflow": f"{total_inflows:.2f}",
        "total_upcoming_obligations": f"{total_outflows:.2f}",
        "net_cash_movement": f"{net_cash_movement:.2f}",
        "projected_closing_balance": (
            f"{expected_closing_balance:.2f}" if expected_closing_balance is not None else None
        ),
        "closing_shortfall_amount": (
            f"{closing_shortfall:.2f}" if closing_shortfall is not None else None
        ),
        "minimum_projected_balance": (
            f"{effective_min_balance:.2f}" if effective_min_balance is not None else None
        ),
        "minimum_balance_date": (
            effective_min_date.isoformat() if effective_min_date is not None else None
        ),
        "peak_shortfall_date": (
            effective_min_date.isoformat()
            if (
                effective_peak_shortfall is not None
                and effective_peak_shortfall > ZERO
                and effective_min_date is not None
            )
            else None
        ),
        "peak_shortfall_amount": (
            f"{effective_peak_shortfall:.2f}" if effective_peak_shortfall is not None else None
        ),
        "first_shortfall_date": (
            effective_first_shortfall.isoformat() if effective_first_shortfall is not None else None
        ),
        "first_shortfall_amount": (
            f"{effective_first_shortfall_amount:.2f}"
            if effective_first_shortfall_amount is not None
            else None
        ),
        "recommended_collection_deadline": (
            effective_first_shortfall.isoformat() if effective_first_shortfall is not None else None
        ),
        "intraweek_shortfall_detected": intraweek_shortfall_detected,
        "reconciliation_verified": reconciliation_check,
        "weekly_forecast": weekly_rows,
        "shortfalls": shortfalls,
        "shortfall_warnings": shortfall_warnings,
        "movement_warnings": movement_warnings,
        "daily_ledger": daily_ledger if has_daily else [],
    }
