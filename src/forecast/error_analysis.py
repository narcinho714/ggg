"""Where do the forecasts go wrong? Error by season, price regime and wind level."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.features.build import OUT_PATH as FEATURES_PATH
from src.forecast.run_m2 import PRED_PATH

OUT = Path("reports/m2_error_analysis.csv")
MODELS = ["naive_24h", "naive_168h", "ridge", "lightgbm", "lightgbm_v2", "lightgbm_v3"]
SEASONS = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
           6: "summer", 7: "summer", 8: "summer", 9: "autumn", 10: "autumn", 11: "autumn"}
SPIKE_GBP_MWH = 150.0  # fixed in advance: an actual price at or above this is a spike hour


def segments(preds, features):
    """Label each test hour by season, actual-price regime and wind level."""
    f = features.loc[preds.index]
    regime = pd.cut(preds["actual"], [-float("inf"), 0, SPIKE_GBP_MWH, float("inf")],
                    right=False, labels=["negative", "normal", "spike"])
    wind = f["wind_fc_mw"] + f["tx_wind_fc_mw"]
    return pd.DataFrame({
        "season": f["month"].map(SEASONS),
        "price_regime": regime.astype(str),
        "wind_level": pd.qcut(wind, 4, labels=["low", "mid_low", "mid_high", "high"]).astype(str),
    }, index=preds.index)


def error_table(preds, seg):
    rows = []
    for by in seg.columns:
        for label, idx in seg.groupby(by).groups.items():
            err = preds.loc[idx, MODELS].sub(preds.loc[idx, "actual"], axis=0)
            for m in MODELS:
                rows.append({"segment": by, "group": label, "model": m, "n_hours": len(idx),
                             "mae": err[m].abs().mean(), "bias": err[m].mean()})
    return pd.DataFrame(rows)


def run():
    preds = pd.read_parquet(PRED_PATH)
    table = error_table(preds, segments(preds, pd.read_parquet(FEATURES_PATH)))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    table.round(3).to_csv(OUT, index=False)
    return table


if __name__ == "__main__":
    t = run()
    for stat in ("mae", "bias"):
        print(f"\n{stat.upper()} (£/MWh)")
        table = t.pivot_table(index=["segment", "group", "n_hours"], columns="model", values=stat)  # NEW
        print(table[MODELS].round(2))                                                               # NEW       
    print(f"\nWritten: {OUT}")
