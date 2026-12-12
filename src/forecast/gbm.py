"""LightGBM price forecasts under the same walk-forward folds as the baselines."""
from __future__ import annotations

import pandas as pd

from src.forecast.baselines import CATEGORICAL, _inputs

# Fixed settings, chosen before seeing any test result. Not tuned on the test days.
LGBM_PARAMS = {
    "n_estimators": 500,
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_child_samples": 50,
    "subsample": 0.8,
    "subsample_freq": 1,
    "colsample_bytree": 0.8,
    "random_state": 42,
    "deterministic": True,
    "verbose": -1,
}


def _gbm_inputs(table, extra=()):
    x = _inputs(table)
    for col in extra:
        x[col] = table[col]
    for col in CATEGORICAL:
        x[col] = x[col].astype("category")
    return x


def lgbm_walk_forward(table, splits, params=None, extra=(), name="lightgbm"):
    """Refit LightGBM on each fold's training days, then forecast that fold's test days.

    extra: additional input columns (must already be leak-safe).
    Returns the forecasts and the gain importance of each input, averaged over folds.
    """
    from lightgbm import LGBMRegressor

    params = {**LGBM_PARAMS, **(params or {})}
    preds, importance = [], []
    for train_days, test_days in splits:
        train = table[table["delivery_date"].isin(train_days)]
        test = table[table["delivery_date"].isin(test_days)]
        x_train = _gbm_inputs(train, extra)
        model = LGBMRegressor(importance_type="gain", **params)
        model.fit(x_train, train["price_gbp_mwh"])
        preds.append(pd.Series(model.predict(_gbm_inputs(test, extra)), index=test.index))
        importance.append(pd.Series(model.feature_importances_, index=x_train.columns))

    imp = pd.concat(importance, axis=1).mean(axis=1)
    imp = (imp / imp.sum()).sort_values(ascending=False).rename("gain_share")
    return pd.concat(preds).rename(name).sort_index(), imp

def lgbm_shape_walk_forward(table, splits, level_forecast, params=None, extra=(),
                            name="lightgbm_v3"):
    """Learn the shape of the day, then add a level from another forecast.

    Training target: each hour's price minus that day's actual average (training days
    only, all in the past). The shape forecast for a test day is re-centred to average
    zero, then the day's level is taken from level_forecast (e.g. LightGBM v2's daily
    average), which uses no actual prices from the test day.
    Hour-picking depends only on the shape, so regret measures the shape model alone.
    """
    from lightgbm import LGBMRegressor

    params = {**LGBM_PARAMS, **(params or {})}
    preds, importance = [], []
    for train_days, test_days in splits:
        train = table[table["delivery_date"].isin(train_days)]
        test = table[table["delivery_date"].isin(test_days)]
        day_mean = train.groupby("delivery_date")["price_gbp_mwh"].transform("mean")  # NEW
        y = train["price_gbp_mwh"] - day_mean                                          # NEW
        x_train = _gbm_inputs(train, extra)
        model = LGBMRegressor(importance_type="gain", **params).fit(x_train, y)

        shape = pd.Series(model.predict(_gbm_inputs(test, extra)), index=test.index)
        shape -= shape.groupby(test["delivery_date"]).transform("mean")
        level = level_forecast.loc[test.index].groupby(test["delivery_date"]).transform("mean")
        preds.append(shape + level)
        importance.append(pd.Series(model.feature_importances_, index=x_train.columns))

    imp = pd.concat(importance, axis=1).mean(axis=1)
    imp = (imp / imp.sum()).sort_values(ascending=False).rename("gain_share")
    return pd.concat(preds).rename(name).sort_index(), imp
