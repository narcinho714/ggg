"""M3: what each forecast is worth to the battery, on the same test days.

For every test day:
  perfect_foresight  optimise on the day's ACTUAL prices (ceiling)
  benchmark          fixed hours (04:00 charge, 18:00 discharge), ignores prices
  <forecast>         optimise on that forecast's prices
Every schedule is settled at ACTUAL prices.

Value captured = (strategy - benchmark) / (perfect foresight - benchmark),
computed on period totals, never day by day (a single day's gap can be zero).
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from src.dispatch.battery import load_battery_params, settle, solve_day
from src.dispatch.benchmark import fixed_window_schedule
from src.forecast.run_m2 import PRED_PATH

DAILY_PATH = Path("data/cache/m3_daily.parquet")
SUMMARY_PATH = Path("reports/m3_summary.json")
MONTHLY_PATH = Path("reports/m3_monthly.csv")
FORECASTS = ["naive_24h", "naive_168h", "ridge", "lightgbm", "lightgbm_v2", "lightgbm_v3"]
HEADLINE = "lightgbm_v3"  # frozen on 6 Dec 2026 by the lowest-combined-regret rule


def run_day(day_rows, params):
    """Net £ per MW for every strategy on one delivery day."""
    actual = day_rows["actual"].to_numpy(dtype=float)
    hours = day_rows.index.tz_convert("Europe/London").hour.to_numpy()
    schedules = {
        "perfect_foresight": solve_day(actual, params),
        "benchmark": fixed_window_schedule(hours, params),
    }
    for f in FORECASTS:
        schedules[f] = solve_day(day_rows[f].to_numpy(dtype=float), params)
    return {name: settle(actual, s, params)["net_gbp"] / params.power_mw
            for name, s in schedules.items()}


def value_captured(daily, strategy):
    gap = daily["perfect_foresight"].sum() - daily["benchmark"].sum()
    gain = daily[strategy].sum() - daily["benchmark"].sum()
    return float(gain / gap) if gap > 0 else float("nan")


def summarise(daily):
    out = {}
    for s in daily.columns:
        x = daily[s]
        out[s] = {
            "mean_gbp_per_mw_day": float(x.mean()),
            "median_gbp_per_mw_day": float(x.median()),
            "total_gbp_per_mw": float(x.sum()),
            "worst_day_gbp_per_mw": float(x.min()),
            "loss_days": int((x < 0).sum()),
            "value_captured": value_captured(daily, s),
        }
    return out


def run(config_path="config/config.yaml"):
    params = load_battery_params(config_path)
    preds = pd.read_parquet(PRED_PATH).sort_index()
    daily = pd.DataFrame(
        {day: run_day(rows, params) for day, rows in preds.groupby("delivery_date")}
    ).T
    daily.index.name = "delivery_date"

    monthly = pd.DataFrame({
        s: daily.groupby(daily.index.to_period("M")).apply(lambda m, s=s: value_captured(m, s))
        for s in FORECASTS
    }).assign(
        benchmark_mean=daily["benchmark"].groupby(daily.index.to_period("M")).mean(),
        perfect_mean=daily["perfect_foresight"].groupby(daily.index.to_period("M")).mean(),
        days=daily["benchmark"].groupby(daily.index.to_period("M")).size(),
    )

    summary = {
        "test_days": int(len(daily)),
        "first_day": str(daily.index.min().date()),
        "last_day": str(daily.index.max().date()),
        "headline_model": HEADLINE,
        "strategies": summarise(daily),
    }
    for path in (DAILY_PATH, SUMMARY_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
    daily.to_parquet(DAILY_PATH)
    SUMMARY_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    monthly.round(3).to_csv(MONTHLY_PATH)
    return summary


if __name__ == "__main__":
    s = run()
    print(f"{s['test_days']} test days, {s['first_day']} to {s['last_day']}; "   # NEW
          f"headline: {s['headline_model']}")                                     # NEW
    order = ["benchmark", *FORECASTS, "perfect_foresight"]
    table = pd.DataFrame(s["strategies"])[order].T
    print(table.round(3).to_string())
    print(f"Written: {SUMMARY_PATH}, {MONTHLY_PATH}, {DAILY_PATH}")
