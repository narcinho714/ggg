"""M3 analysis: where the remaining gap is lost, how certain the results are, and a chart."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.backtest.run_m3 import DAILY_PATH, FORECASTS, HEADLINE, value_captured
from src.forecast.run_m2 import PRED_PATH

OUT_JSON = Path("reports/m3_analysis.json")
OUT_PNG = Path("reports/m3_ladder.png")
SPIKE_GBP_MWH = 150.0   # same threshold as the M2 error analysis, fixed in advance
BLOCK_DAYS = 7          # resample whole weeks, because neighbouring days are alike
N_BOOT = 2000
SEED = 42


def extreme_days(preds):
    """True for delivery days with any spike (>= £150) or negative actual hour."""
    a = preds.groupby("delivery_date")["actual"]
    return (a.max() >= SPIKE_GBP_MWH) | (a.min() < 0)


def gap_breakdown(daily, extreme):
    """Per day type: days, mean £/MW/day, value captured, and share of the headline's
    remaining gap to perfect foresight."""
    shortfall = daily["perfect_foresight"] - daily[HEADLINE]
    out = {}
    for label, mask in (("extreme_days", extreme), ("ordinary_days", ~extreme)):
        d = daily[mask.reindex(daily.index).fillna(False)]
        out[label] = {
            "days": int(len(d)),
            "mean_gbp_per_mw_day": {s: float(d[s].mean()) for s in d.columns},
            "value_captured": {s: value_captured(d, s) for s in FORECASTS},
            "share_of_headline_shortfall": float(shortfall[d.index].sum() / shortfall.sum()),
        }
    return out


def block_bootstrap(daily, stat, n_boot=N_BOOT, block=BLOCK_DAYS, seed=SEED):
    """5th-95th percentile of `stat` over resampled runs of consecutive test days."""
    rng = np.random.default_rng(seed)
    n = len(daily)
    starts = np.arange(n - block + 1)
    n_blocks = int(np.ceil(n / block))
    vals = []
    for _ in range(n_boot):
        pick = rng.choice(starts, n_blocks)
        rows = np.concatenate([np.arange(s, s + block) for s in pick])[:n]
        vals.append(stat(daily.iloc[rows]))
    return [float(np.percentile(vals, 5)), float(np.percentile(vals, 95))]


def uncertainty(daily):
    out = {f"value_captured_{s}": block_bootstrap(daily, lambda d, s=s: value_captured(d, s))
           for s in FORECASTS}
    pairs = [("lightgbm_v3", "ridge"), ("lightgbm_v2", "lightgbm_v3"), ("ridge", "naive_24h")]
    for a, b in pairs:
        out[f"gbp_per_mw_day_{a}_minus_{b}"] = block_bootstrap(
            daily, lambda d, a=a, b=b: (d[a] - d[b]).mean()
        )
    return out


def ladder_chart(daily, path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    order = ["benchmark", *FORECASTS, "perfect_foresight"]
    means = daily[order].mean()
    colours = ["#9AA5B1"] + ["#5B8DB8"] * len(FORECASTS) + ["#1F3A5F"]
    colours[order.index(HEADLINE)] = "#E07B39"
    fig, ax = plt.subplots(figsize=(9, 4.5))
    ax.barh(order[::-1], means[order[::-1]], color=colours[::-1])
    for i, v in enumerate(means[order[::-1]]):
        ax.text(v + 0.3, i, f"£{v:.2f}", va="center", fontsize=9)
    ax.set_xlabel("Net revenue, £ per MW per day (mean over test days)")
    ax.set_title(f"Battery revenue by schedule, {len(daily)} test days (headline in orange)")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def run():
    daily = pd.read_parquet(DAILY_PATH)
    extreme = extreme_days(pd.read_parquet(PRED_PATH))
    result = {
        "headline_model": HEADLINE,
        "spike_threshold_gbp_mwh": SPIKE_GBP_MWH,
        "breakdown": gap_breakdown(daily, extreme),
        "bootstrap": {"method": f"block bootstrap, {BLOCK_DAYS}-day blocks, {N_BOOT} draws, "
                                "5th-95th percentile", **uncertainty(daily)},
    }
    OUT_JSON.write_text(json.dumps(result, indent=2), encoding="utf-8")
    ladder_chart(daily, OUT_PNG)
    return result


if __name__ == "__main__":
    r = run()
    for label, b in r["breakdown"].items():
        share = b["share_of_headline_shortfall"]
        print(f"\n{label}: {b['days']} days, {share:.0%} of the headline's shortfall")
        print("  value captured:", {k: round(v, 3) for k, v in b["value_captured"].items()})
    print("\n5-95% ranges:")
    for k, v in r["bootstrap"].items():
        if k != "method":
            print(f"  {k}: {v[0]:.3f} to {v[1]:.3f}")
    print(f"\nWritten: {OUT_JSON}, {OUT_PNG}")
