"""M2: score every forecast variant under walk-forward validation and save everything."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from src.features.build import OUT_PATH as FEATURES_PATH
from src.forecast.baselines import naive_forecasts, ridge_walk_forward
from src.forecast.evaluate import score
from src.forecast.gbm import lgbm_shape_walk_forward, lgbm_walk_forward
from src.forecast.shape_features import SHAPE_FEATURES, add_shape_features
from src.forecast.splits import load_split_settings, walk_forward_splits

PRED_PATH = Path("data/cache/m2_predictions.parquet")
SUMMARY_PATH = Path("reports/m2_baselines.json")
BY_HOUR_PATH = Path("reports/m2_mae_by_hour.csv")
IMPORTANCE_PATH = Path("reports/m2_lgbm_importance.csv")

# Every variant ever tried is listed here and reported, not only the best one.
VARIANT_LOG = {
    "naive_24h": "Same hour yesterday.",
    "naive_168h": "Same hour last week.",
    "ridge": "Ridge regression, base features (week 4).",
    "lightgbm": "LightGBM, base features, fixed settings (week 5).",
    "lightgbm_v2": "LightGBM v2: base features plus 12 day-shape features "
                   "(yesterday's shape and ranks, tomorrow's wind and solar profile). "
                   "Same settings as lightgbm. Added 6 Dec 2026 after seeing M2 results.",
    "lightgbm_v3": "LightGBM v3: same inputs and settings as v2, but trained on each hour's "
                   "price relative to the day's average (shape); the day's level comes from "
                   "v2. Added 6 Dec 2026 after seeing M2 results.",
}


def run(config_path="config/config.yaml"):
    table = pd.read_parquet(FEATURES_PATH)
    min_train, step = load_split_settings(config_path)
    splits = list(walk_forward_splits(table["delivery_date"], min_train, step))

    ridge = ridge_walk_forward(table, splits)
    lgbm, imp_v1 = lgbm_walk_forward(table, splits)
    shaped = add_shape_features(table)
    lgbm_v2, imp_v2 = lgbm_walk_forward(shaped, splits, extra=SHAPE_FEATURES, name="lightgbm_v2")
    lgbm_v3, imp_v3 = lgbm_shape_walk_forward(shaped, splits, lgbm_v2, extra=SHAPE_FEATURES)
    test = table.loc[ridge.index]
    preds = naive_forecasts(test).assign(
        ridge=ridge, lightgbm=lgbm, lightgbm_v2=lgbm_v2, lightgbm_v3=lgbm_v3
    )
    summary = {
        "validation": {
            "min_train_days": min_train,
            "step_days": step,
            "folds": len(splits),
            "first_test_day": str(splits[0][1][0].date()),
            "last_test_day": str(splits[-1][1][-1].date()),
        },
        "variant_log": VARIANT_LOG,
        "models": {name: score(test, preds[name]) for name in preds},
    }

    err = preds.sub(test["price_gbp_mwh"], axis=0).abs()
    by_hour = err.groupby(test["hour_local"]).mean().round(3)
    importance = pd.concat(
    {"lightgbm": imp_v1, "lightgbm_v2": imp_v2, "lightgbm_v3": imp_v3}, axis=1
    ).round(4)

    out = preds.assign(delivery_date=test["delivery_date"], actual=test["price_gbp_mwh"])
    for path in (PRED_PATH, SUMMARY_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(PRED_PATH)
    SUMMARY_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    by_hour.to_csv(BY_HOUR_PATH)
    importance.to_csv(IMPORTANCE_PATH)
    return summary, importance


if __name__ == "__main__":
    summary, importance = run()
    v = summary["validation"]
    print(f"{v['folds']} folds, test days {v['first_test_day']} to {v['last_test_day']}")
    models = pd.DataFrame(summary["models"])
    models.loc["combined_regret"] = (
        models.loc["cheapest_hour_regret"] + models.loc["dearest_hour_regret"]
    )
    print(models.round(3))
    print("\nTop 10 inputs, LightGBM v2 (share of gain):")
    print(importance["lightgbm_v2"].sort_values(ascending=False).head(10))
    print(f"\nWritten: {SUMMARY_PATH}, {BY_HOUR_PATH}, {IMPORTANCE_PATH}, {PRED_PATH}")