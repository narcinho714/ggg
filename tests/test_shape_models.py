import numpy as np
import pandas as pd
import pytest

from src.forecast.gbm import lgbm_shape_walk_forward
from src.forecast.shape_features import SHAPE_FEATURES, add_shape_features
from src.forecast.splits import walk_forward_splits

pytest.importorskip("lightgbm")
FAST = {"n_estimators": 20}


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


def _bump_one_day(t, day):
    t2 = t.copy()
    t2.loc[t2["delivery_date"] == day, "price_gbp_mwh"] += 999.0
    return t2


def test_shape_features_cannot_see_actual_prices(table):
    day = table["delivery_date"].iloc[30 * 24]
    before = add_shape_features(table)[SHAPE_FEATURES]
    after = add_shape_features(_bump_one_day(table, day))[SHAPE_FEATURES]
    pd.testing.assert_frame_equal(before, after)


def test_v3_level_comes_from_level_forecast(table):
    t = add_shape_features(table)
    splits = list(walk_forward_splits(t["delivery_date"], 30, 10))
    level = pd.Series(50.0, index=t.index)
    v3, _ = lgbm_shape_walk_forward(t, splits, level, params=FAST, extra=SHAPE_FEATURES)
    daily = v3.groupby(t.loc[v3.index, "delivery_date"]).mean()
    assert np.allclose(daily, 50.0)


def test_v3_forecast_ignores_its_own_test_day(table):
    t = add_shape_features(table)
    splits = list(walk_forward_splits(t["delivery_date"], 30, 10))
    level = pd.Series(50.0, index=t.index)
    test_day = splits[0][1][3]
    a, _ = lgbm_shape_walk_forward(t, splits, level, params=FAST, extra=SHAPE_FEATURES)
    b, _ = lgbm_shape_walk_forward(_bump_one_day(t, test_day), splits, level,
                                   params=FAST, extra=SHAPE_FEATURES)
    on_day = t.loc[a.index, "delivery_date"] == test_day
    assert np.allclose(a[on_day], b[on_day])
