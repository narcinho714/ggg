"""Week 7, part A: bearish, central and bullish market scenarios.

The headline model (LightGBM v3: v2 sets each day's level, v3 the shape) is trained on
real data in each walk-forward fold, then asked to forecast the test days with the
wind and demand forecasts shifted. Recent prices are left as they were.

These are illustrative stresses, not predictions. Shifted inputs are clipped to the
range seen in each fold's training data, because tree models cannot extrapolate.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.dispatch.battery import load_battery_params, settle, solve_day
from src.features.build import OUT_PATH as FEATURES_PATH
from src.forecast.gbm import LGBM_PARAMS, _gbm_inputs
from src.forecast.shape_features import SHAPE_FEATURES, add_shape_features
from src.forecast.splits import load_split_settings, walk_forward_splits

OUT_JSON = Path("reports/scenarios.json")
OUT_CURVES = Path("reports/scenario_curves.csv")
OUT_PNG = Path("reports/scenario_curves.png")
LONDON = "Europe/London"

# Fixed before running; labelled illustrative.
SCENARIOS = {
    "bearish": {"wind": +0.15, "demand": -0.03},
    "central": {"wind": 0.0, "demand": 0.0},
    "bullish": {"wind": -0.15, "demand": +0.03},
}
WIND_COLS = ["wind_fc_mw", "tx_wind_fc_mw"]
DEMAND_COLS = ["demand_fc_max_mw", "demand_fc_min_mw"]


def shift_inputs(test, train, wind, demand):
    """Scale wind and demand forecasts, clipped to the training range. Returns the
    shifted table and the share of values that hit a clip."""
    t = test.copy()
    clipped, total = 0, 0
    for cols, change in ((WIND_COLS, wind), (DEMAND_COLS, demand)):
        for c in cols:
            # Never push a value beyond the training range, unless it was already there.
            lo = np.minimum(train[c].min(), t[c])
            hi = np.maximum(train[c].max(), t[c])
            raw = t[c] * (1 + change)
            t[c] = raw.clip(lo, hi)
            clipped += int((raw != t[c]).sum())
            total += len(raw)
    t["demand_fc_range_mw"] = test["demand_fc_range_mw"] * (1 + demand)
    return add_shape_features(t), clipped / total


def scenario_forecasts(table, splits):
    """Fit v2 (level) and v3 (shape) once per fold; forecast every scenario."""
    from lightgbm import LGBMRegressor

    base = add_shape_features(table)
    out = {name: [] for name in SCENARIOS}
    clip_share = {name: [] for name in SCENARIOS}
    for train_days, test_days in splits:
        train = base[base["delivery_date"].isin(train_days)]
        test = table[table["delivery_date"].isin(test_days)]
        x_train = _gbm_inputs(train, SHAPE_FEATURES)
        level_model = LGBMRegressor(**LGBM_PARAMS).fit(x_train, train["price_gbp_mwh"])
        day_mean = train.groupby("delivery_date")["price_gbp_mwh"].transform("mean")  # NEW
        y_shape = train["price_gbp_mwh"] - day_mean                                    # NEW
        shape_model = LGBMRegressor(**LGBM_PARAMS).fit(x_train, y_shape)

        for name, s in SCENARIOS.items():
            shifted, share = shift_inputs(test, train, s["wind"], s["demand"])
            x = _gbm_inputs(shifted, SHAPE_FEATURES)
            day = shifted["delivery_date"]
            level = pd.Series(level_model.predict(x), index=shifted.index)  # NEW
            level = level.groupby(day).transform("mean")                    # NEW
            shape = pd.Series(shape_model.predict(x), index=shifted.index)
            shape -= shape.groupby(day).transform("mean")
            out[name].append(level + shape)
            clip_share[name].append(share)
    preds = pd.DataFrame({n: pd.concat(v).sort_index() for n, v in out.items()})
    return preds, {n: float(np.mean(v)) for n, v in clip_share.items()}


def battery_revenue(prices, delivery_date, params):
    """Mean £/MW/day for a battery optimised and paid on the scenario's prices."""
    vals = []
    for _, p in prices.groupby(delivery_date):
        a = p.to_numpy(dtype=float)
        vals.append(settle(a, solve_day(a, params), params)["net_gbp"] / params.power_mw)
    return float(np.mean(vals))


def run(config_path="config/config.yaml"):
    table = pd.read_parquet(FEATURES_PATH)
    params = load_battery_params(config_path)
    splits = list(walk_forward_splits(table["delivery_date"], *load_split_settings(config_path)))
    preds, clip_share = scenario_forecasts(table, splits)
    day = table.loc[preds.index, "delivery_date"]
    hour = preds.index.tz_convert(LONDON).hour

    daily_max = preds.groupby(day).max()
    daily_min = preds.groupby(day).min()
    summary = {
        "note": "Illustrative stresses of the headline model, not predictions.",
        "settings": SCENARIOS,
        "scenarios": {
            n: {
                "mean_price_gbp_mwh": float(preds[n].mean()),
                "mean_daily_spread_gbp_mwh": float((daily_max[n] - daily_min[n]).mean()),
                "negative_price_hours": int((preds[n] < 0).sum()),
                "battery_gbp_per_mw_day": battery_revenue(preds[n], day, params),
                "share_of_inputs_clipped": clip_share[n],
            }
            for n in SCENARIOS
        },
    }
    curves = preds.groupby(hour).mean().round(2)
    curves.index.name = "hour_local"

    OUT_JSON.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    curves.to_csv(OUT_CURVES)
    _chart(curves, OUT_PNG)
    return summary, preds


def _chart(curves, path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colours = {"bearish": "#5B8DB8", "central": "#1F3A5F", "bullish": "#E07B39"}
    fig, ax = plt.subplots(figsize=(8, 4))
    for name in curves.columns:
        ax.plot(curves.index, curves[name], label=name, color=colours[name], linewidth=2)
    ax.set_xlabel("Hour of day (UK time)")
    ax.set_ylabel("Average forecast price (£/MWh)")
    ax.set_title("Scenario price curves (illustrative stresses)")
    ax.set_xticks(range(0, 24, 3))
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    s, _ = run()
    print(s["note"])
    print(pd.DataFrame(s["scenarios"]).round(3).to_string())
    print(f"\nWritten: {OUT_JSON}, {OUT_CURVES}, {OUT_PNG}")
