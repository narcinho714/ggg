"""Lever 1 features: the shape of the day, built only from columns already leak-safe.

Yesterday's shape comes from price_lag_24h (D-1 prices, public before the cut-off).
Tomorrow's wind and solar profile comes from forecasts issued before the cut-off.
"""
from __future__ import annotations

import pandas as pd

SHAPE_FEATURES = [
    "prev_day_max", "prev_day_min", "lag24_pos_in_prev_day", "lag24_rank",
    "lag168_rank", "wind_day_mean", "wind_day_min", "wind_day_max",
    "wind_rel_to_day", "wind_rank", "solar_day_max", "solar_rel_to_day",
]


def add_shape_features(table):
    t = table.copy()
    day = t.groupby("delivery_date")

    # Yesterday's daily shape, from the same-hour-yesterday prices.
    t["prev_day_max"] = day["price_lag_24h"].transform("max")
    t["prev_day_min"] = day["price_lag_24h"].transform("min")
    span = (t["prev_day_max"] - t["prev_day_min"]).where(lambda s: s > 0)
    t["lag24_pos_in_prev_day"] = (t["price_lag_24h"] - t["prev_day_min"]) / span
    t["lag24_rank"] = day["price_lag_24h"].rank(pct=True)
    t["lag168_rank"] = day["price_lag_168h"].rank(pct=True)

    # Tomorrow's wind and solar profile across the day.
    wind = t["wind_fc_mw"] + t["tx_wind_fc_mw"]
    wday = wind.groupby(t["delivery_date"])
    t["wind_day_mean"] = wday.transform("mean")
    t["wind_day_min"] = wday.transform("min")
    t["wind_day_max"] = wday.transform("max")
    t["wind_rel_to_day"] = wind - t["wind_day_mean"]
    t["wind_rank"] = wday.rank(pct=True)
    t["solar_day_max"] = day["solar_fc_mw"].transform("max")
    t["solar_rel_to_day"] = t["solar_fc_mw"] - day["solar_fc_mw"].transform("mean")
    return t