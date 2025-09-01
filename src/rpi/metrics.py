from __future__ import annotations

import numpy as np
import pandas as pd


def weighted_centroid(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> tuple[float, float]:
    W = float(w.sum())
    if W == 0.0:
        return float(np.nan), float(np.nan)
    return float((x * w).sum() / W), float((y * w).sum() / W)


def sse_weighted(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    # SSE = sum w*||p||^2 - W*||mu||^2
    W = float(w.sum())
    if W == 0.0:
        return 0.0
    sum_sq = (w * (x * x + y * y)).sum()
    mx = (x * w).sum() / W
    my = (y * w).sum() / W
    mu_sq = W * (mx * mx + my * my)
    return float(sum_sq - mu_sq)


def compute_district_metrics(
    blocks_df: pd.DataFrame,
    district_col: str = "DISTRICT",
    pop_col: str = "POP",
    x_col: str = "x",
    y_col: str = "y",
) -> list[dict]:
    out: list[dict] = []
    for d, grp in blocks_df.groupby(district_col):
        w = grp[pop_col].to_numpy(dtype=float)
        x = grp[x_col].to_numpy(dtype=float)
        y = grp[y_col].to_numpy(dtype=float)
        W = float(w.sum())
        sse = sse_weighted(x, y, w)
        mx, my = weighted_centroid(x, y, w)
        out.append({
            "district": str(d),
            "W": W,
            "mx": mx,
            "my": my,
            "sse": sse,
            "pairwise_total": 2.0 * W * sse,
        })
    return out


def sum_pairwise_total_from_metrics(metrics: list[dict]) -> float:
    return float(sum(m["pairwise_total"] for m in metrics))

