import numpy as np
import pandas as pd

from src.backtest.run_m3 import FORECASTS, run_day, value_captured
from src.dispatch.battery import BatteryParams

PARAMS = BatteryParams(
    power_mw=20.0, energy_mwh=20.0, round_trip_efficiency=0.85, soc_min_fraction=0.10,
    soc_max_fraction=0.90, max_cycles_per_day=1, end_of_day_soc_fraction=0.10,
    degradation_cost_gbp_per_mwh=5.0,
)


def _day(forecast_fn):
    idx = pd.date_range("2025-06-10 23:00", periods=24, freq="h", tz="UTC")  # one BST day
    actual = 60 + 30 * np.sin((np.arange(24) - 6) / 24 * 2 * np.pi)
    rows = pd.DataFrame({"actual": actual}, index=idx)
    for f in FORECASTS:
        rows[f] = forecast_fn(actual)
    return rows


def test_perfect_forecast_reproduces_perfect_foresight():
    out = run_day(_day(lambda a: a), PARAMS)
    for f in FORECASTS:
        assert np.isclose(out[f], out["perfect_foresight"])


def test_no_strategy_beats_perfect_foresight():
    rng = np.random.default_rng(0)
    out = run_day(_day(lambda a: a + rng.normal(0, 20, len(a))), PARAMS)
    assert all(v <= out["perfect_foresight"] + 1e-6 for v in out.values())


def test_value_captured_endpoints():
    daily = pd.DataFrame({"benchmark": [10.0, 20.0], "perfect_foresight": [30.0, 40.0],
                          "half": [20.0, 30.0]})
    assert value_captured(daily, "benchmark") == 0.0
    assert value_captured(daily, "perfect_foresight") == 1.0
    assert value_captured(daily, "half") == 0.5