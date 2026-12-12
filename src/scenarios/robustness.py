"""Week 7, part B: does the headline value of a forecast survive changed assumptions?

Every test reuses the saved forecasts (data/cache/m2_predictions.parquet) and the
week 2 battery optimiser. Each schedule is settled at ACTUAL prices.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from src.backtest.run_m3 import DAILY_PATH, HEADLINE
from src.dispatch.battery import load_battery_params, settle, solve_day
from src.dispatch.benchmark import fixed_window_schedule
from src.forecast.run_m2 import PRED_PATH

OUT_CSV = Path("reports/robustness.csv")
OUT_PNG = Path("reports/robustness_error_curve.png")
LONDON = "Europe/London"

# All settings fixed before running. Benchmark hours for the larger batteries are
# a priori extensions of the 04:00 / 18:00 rule, not fitted to the data.
DEGRADATION_COSTS = [0.0, 15.0]                       # central £5 comes from M3
ERROR_SCALES = [0.0, 0.5, 1.25, 1.5, 2.0]             # 1.0 is the M3 headline
BATTERY_VARIANTS = {
    "2-hour battery (20 MW / 40 MWh)": (
        {"energy_mwh": 40.0}, {"charge_hours": (3, 4), "discharge_hours": (17, 18)}),
    "2 cycles per day": (
        {"max_cycles_per_day": 2.0}, {"charge_hours": (4, 13), "discharge_hours": (8, 18)}),
}


def _day_values(preds, params, columns, bench_kwargs=None):
    """Net £/MW per day for perfect foresight, the fixed-hour benchmark and each column."""
    rows = []
    for day, g in preds.groupby("delivery_date"):
        actual = g["actual"].to_numpy(dtype=float)
        hours = g.index.tz_convert(LONDON).hour.to_numpy()
        scheds = {
            "perfect_foresight": solve_day(actual, params),
            "benchmark": fixed_window_schedule(hours, params, **(bench_kwargs or {})),
        }
        for c in columns:
            scheds[c] = solve_day(g[c].to_numpy(dtype=float), params)
        rows.append({"delivery_date": day,
                     **{k: settle(actual, s, params)["net_gbp"] / params.power_mw
                        for k, s in scheds.items()}})
    return pd.DataFrame(rows).set_index("delivery_date")


def _row(test, setting, daily, strategy, bench="benchmark"):
    gap = daily["perfect_foresight"].sum() - daily[bench].sum()
    gain = daily[strategy].sum() - daily[bench].sum()
    return {
        "test": test,
        "setting": setting,
        "benchmark_gbp_per_mw_day": daily[bench].mean(),
        "forecast_gbp_per_mw_day": daily[strategy].mean(),
        "perfect_gbp_per_mw_day": daily["perfect_foresight"].mean(),
        "forecast_gain_gbp_per_mw_day": daily[strategy].mean() - daily[bench].mean(),
        "value_captured": gain / gap if gap > 0 else np.nan,
    }


def run(config_path="config/config.yaml"):
    params = load_battery_params(config_path)
    preds = pd.read_parquet(PRED_PATH).sort_index()
    central = pd.read_parquet(DAILY_PATH)
    label = f"£{params.degradation_cost_gbp_per_mwh:g}/MWh, 20 MW / 20 MWh, 1 cycle"  # NEW
    rows = [_row("central (M3)", label, central, HEADLINE)]                           # NEW

    # 1. Stronger benchmark: dispatch on yesterday's prices (the naive_24h schedule).
    rows.append(_row("stronger benchmark", "optimise on yesterday's prices", central, HEADLINE,
                     bench="naive_24h"))

    # 2. Degradation cost.
    for cost in DEGRADATION_COSTS:
        daily = _day_values(preds, replace(params, degradation_cost_gbp_per_mwh=cost), [HEADLINE])
        rows.append(_row("degradation cost", f"£{cost:g}/MWh", daily, HEADLINE))

    # 3. Battery size and cycling.
    for name, (changes, bench_kwargs) in BATTERY_VARIANTS.items():
        daily = _day_values(preds, replace(params, **changes), [HEADLINE], bench_kwargs)
        rows.append(_row("battery", name, daily, HEADLINE))

    # 4. Forecast accuracy: scale the headline forecast's own errors.
    err = preds[HEADLINE] - preds["actual"]
    stressed = preds[["actual", "delivery_date"]].copy()
    cols = []
    for k in ERROR_SCALES:
        col = f"error_x{k:g}"
        stressed[col] = preds["actual"] + k * err
        cols.append(col)
    daily = _day_values(stressed, params, cols)
    for k, col in zip(ERROR_SCALES, cols, strict=True):   # NEW: added strict=True

        rows.append(_row("forecast error scale", f"{k:g}x headline error", daily, col))
    rows.append(_row("forecast error scale", "1x headline error", central, HEADLINE))

    table = pd.DataFrame(rows)
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    table.round(4).to_csv(OUT_CSV, index=False)
    _error_curve(table, OUT_PNG)
    return table


def _error_curve(table, path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    t = table[table["test"] == "forecast error scale"].copy()
    t["scale"] = t["setting"].str.extract(r"([\d.]+)x").astype(float)
    t = t.sort_values("scale")
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot(t["scale"], t["value_captured"] * 100, marker="o", color="#1F3A5F")
    ax.axvline(1.0, color="#E07B39", linestyle="--", linewidth=1)
    ax.text(1.03, 5, "headline forecast", color="#E07B39", fontsize=9)
    ax.set_xlabel("Forecast error, as a multiple of the headline model's error")
    ax.set_ylabel("Value captured (%)")
    ax.set_title("How battery value falls as forecasts get worse")
    ax.set_ylim(0, 105)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    t = run()
    show = t.copy()
    show["value_captured"] = (show["value_captured"] * 100).round(1).astype(str) + "%"
    print(show.round(2).to_string(index=False))
    print(f"\nWritten: {OUT_CSV}, {OUT_PNG}")
