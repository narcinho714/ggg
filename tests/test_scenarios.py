import numpy as np
import pandas as pd
import pytest

from src.forecast.gbm import lgbm_shape_walk_forward, lgbm_walk_forward
from src.forecast.shape_features import SHAPE_FEATURES, add_shape_features
from src.forecast.splits import walk_forward_splits
from src.scenarios.market import scenario_forecasts, shift_inputs

pytest.importorskip("lightgbm")


@pytest.fixture
def table():
    idx = pd.date_range("2025-01-01", periods=60 * 24, freq="h", tz="UTC")
    rng = np.random.default_rng(0)
    local = idx.tz_convert("Europe/London")
    t = pd.DataFrame(index=idx)
    t["delivery_date"] = pd.to_datetime(local.date)
    t["hour_local"], t["day_of_week"], t["month"] = local.hour, local.day_of_week, local.month
    for c in ["price_lag_24h", "price_lag_168h", "price_prev_day_mean", "demand_fc_max_mw",
              "demand_fc_min_mw", "demand_fc_range_mw", "wind_fc_mw", "solar_fc_mw",
              "tx_wind_fc_mw", "tx_wind_capacity_mw"]:
        t[c] = rng.normal(size=len(t))
    t["is_weekend"], t["is_bank_holiday"] = t["day_of_week"] >= 5, False
    noise = rng.normal(size=len(t))                                                  # NEW
    t["price_gbp_mwh"] = 60 + 10 * t["price_lag_24h"] - 5 * t["wind_fc_mw"] + noise  # NEW
    return t


def test_central_scenario_reproduces_headline_forecast(table):
    splits = list(walk_forward_splits(table["delivery_date"], 30, 10))
    preds, _ = scenario_forecasts(table, splits)
    s = add_shape_features(table)
    v2, _ = lgbm_walk_forward(s, splits, extra=SHAPE_FEATURES, name="v2")
    v3, _ = lgbm_shape_walk_forward(s, splits, v2, extra=SHAPE_FEATURES)
    assert np.allclose(preds["central"], v3.loc[preds.index])


def test_shift_never_leaves_training_range(table):
    train, test = table.iloc[: 30 * 24], table.iloc[30 * 24:]
    shifted, _ = shift_inputs(test, train, wind=+5.0, demand=+5.0)
    for c in ["wind_fc_mw", "tx_wind_fc_mw", "demand_fc_max_mw", "demand_fc_min_mw"]:
        assert (shifted[c] <= np.maximum(train[c].max(), test[c])).all()
