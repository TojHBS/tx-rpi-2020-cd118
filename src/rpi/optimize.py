from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely import ops as sops
from shapely.affinity import translate
from shapely.geometry import LineString, Polygon

from .metrics import sse_weighted, compute_district_metrics, sum_pairwise_total_from_metrics


@dataclass
class PowerDiagramResult:
    assignment: np.ndarray  # cluster id per row
    centers: np.ndarray  # (K, 2)
    weights: np.ndarray  # (K,)
    metrics: list[dict]
    pairwise_total: float


def _init_centers_from_districts(blocks: gpd.GeoDataFrame, district_col: str, pop_col: str,
                                 x_col: str, y_col: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return centers (K,2), weights (zeros), and label mapping (district->index)."""
    districts = sorted([str(d) for d in blocks[district_col].dropna().unique()])
    idx_map = {d: i for i, d in enumerate(districts)}
    K = len(districts)
    centers = np.zeros((K, 2), dtype=float)
    for d, grp in blocks.groupby(district_col):
        if pd.isna(d):
            continue
        i = idx_map[str(d)]
        w = grp[pop_col].to_numpy(dtype=float)
        x = grp[x_col].to_numpy(dtype=float)
        y = grp[y_col].to_numpy(dtype=float)
        W = w.sum()
        if W <= 0:
            centers[i] = np.array([x.mean(), y.mean()])
        else:
            centers[i] = np.array([(x * w).sum() / W, (y * w).sum() / W])
    weights = np.zeros(K, dtype=float)
    return centers, weights, np.array(districts)


def _assign_blocks_power(xy: np.ndarray, centers: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Return argmin_j(||x - z_j||^2 - w_j) for each x."""
    # Compute squared distances efficiently: ||x||^2 - 2 x·z + ||z||^2
    X2 = (xy[:, 0] ** 2 + xy[:, 1] ** 2)[:, None]  # (N,1)
    Z2 = (centers[:, 0] ** 2 + centers[:, 1] ** 2)[None, :]  # (1,K)
    XZ = xy @ centers.T  # (N,K)
    power = X2 - 2.0 * XZ + Z2 - weights[None, :]
    return np.argmin(power, axis=1)


def _update_centers(xy: np.ndarray, w: np.ndarray, assign: np.ndarray, K: int) -> np.ndarray:
    centers = np.zeros((K, 2), dtype=float)
    for k in range(K):
        mask = assign == k
        wk = w[mask].sum()
        if wk <= 0:
            centers[k] = centers[k]  # unchanged
        else:
            centers[k, 0] = (xy[mask, 0] * w[mask]).sum() / wk
            centers[k, 1] = (xy[mask, 1] * w[mask]).sum() / wk
    return centers


def _subgradient_update_weights(assign: np.ndarray, w: np.ndarray, pop: np.ndarray, cap: float,
                                lr: float) -> np.ndarray:
    """One step of subgradient ascent on dual to match capacities: w <- w + lr * (M - cap)."""
    K = w.shape[0]
    M = np.zeros(K, dtype=float)
    # Aggregate assigned mass
    np.add.at(M, assign, pop)
    g = M - cap
    # Remove mean (weights defined up to constant)
    g = g - g.mean()
    return w + lr * g


def _pairwise_total_from_assignment(xy: np.ndarray, pop: np.ndarray, assign: np.ndarray, K: int) -> float:
    total = 0.0
    for k in range(K):
        mask = assign == k
        w = pop[mask]
        if w.sum() == 0:
            continue
        x = xy[mask, 0]
        y = xy[mask, 1]
        sse = sse_weighted(x, y, w)
        Wk = w.sum()
        total += 2.0 * Wk * sse
    return float(total)


def optimize_power_diagram_blocks(
    blocks: gpd.GeoDataFrame,
    district_col: str = "DISTRICT",
    pop_col: str = "POP",
    x_col: str = "x",
    y_col: str = "y",
    max_iter: int = 30,
    lr: float = 0.5,
    tol: float = 0.001,
    seed: int = 0,
    inner_bal_iters: int = 20,
) -> dict:
    """
    Capacity-constrained power-diagram optimization (blocks), following Fryer-Holden:
    - Initialize sites (centers) from actual districts' weighted centroids.
    - Alternate: power assignment -> weight update (balance) -> center update.
    - Stop when capacities are within tolerance and objective stabilizes.
    Returns dict with assignment, centers, weights, metrics, pairwise_total.
    """
    rng = np.random.default_rng(seed)
    centers, weights, labels = _init_centers_from_districts(blocks, district_col, pop_col, x_col, y_col)
    K = centers.shape[0]
    xy = blocks[[x_col, y_col]].to_numpy(dtype=float)
    pop = blocks[pop_col].to_numpy(dtype=float)

    # Normalize coordinates for numerical stability
    mean = xy.mean(axis=0)
    scale = max(xy.std(axis=0).max(), 1.0)
    xy_n = (xy - mean) / scale
    centers = (centers - mean) / scale
    total_pop = float(pop.sum())
    cap = total_pop / K

    # Initial assignment (Voronoi)
    assign = _assign_blocks_power(xy_n, centers, weights)
    last_total = _pairwise_total_from_assignment(xy, pop, assign, K)

    for it in range(max_iter):
        # Balance masses via subgradient steps on weights for a few inner iterations
        for _ in range(inner_bal_iters):
            weights = _subgradient_update_weights(assign, weights, pop, cap, lr)
            assign = _assign_blocks_power(xy_n, centers, weights)

        # Recompute centers (weighted centroids)
        centers = _update_centers(xy_n, pop, assign, K)

        # Objective
        total = _pairwise_total_from_assignment(xy, pop, assign, K)
        rel_improv = (last_total - total) / max(1e-9, last_total)
        last_total = total

        # Capacity deviation
        M = np.zeros(K, dtype=float)
        np.add.at(M, assign, pop)
        max_dev = float(np.max(np.abs(M - cap)) / cap)

        if rel_improv < 1e-4 and max_dev <= tol:
            break

        # Reduce lr to settle
        lr *= 0.7

    # Metrics per cluster
    # Create a pseudo-district label per cluster index
    pseudo = blocks.copy()
    pseudo["DISTRICT"] = assign.astype(int)
    metrics = compute_district_metrics(pseudo, district_col="DISTRICT", pop_col=pop_col, x_col=x_col, y_col=y_col)
    pairwise_total = sum_pairwise_total_from_metrics(metrics)

    return {
        "assignment": assign.astype(int).tolist(),
        "centers": centers.tolist(),
        "weights": weights.tolist(),
        "metrics": metrics,
        "pairwise_total": pairwise_total,
    }


def _big_bounding_rect(poly: Polygon, pad: float = 200_000.0) -> Polygon:
    minx, miny, maxx, maxy = poly.bounds
    return Polygon([(minx - pad, miny - pad), (maxx + pad, miny - pad), (maxx + pad, maxy + pad), (minx - pad, maxy + pad)])


def _split_rect_with_line(rect: Polygon, a: float, b: float, c: float) -> tuple[Polygon, Polygon]:
    """Split a rectangle by the line a x + b y = c. Returns two polygons."""
    # Find two points on the line
    if abs(b) >= abs(a):
        x0, y0 = 0.0, c / b
        x1, y1 = 1.0, (c - a * 1.0) / b
    else:
        x0, y0 = c / a, 0.0
        x1, y1 = (c - b * 1.0) / a, 1.0
    # Direction along the line
    dx, dy = (-(b), a)
    L = max(rect.length, rect.area)  # just a large scalar
    p0 = np.array([(x0 + x1) / 2, (y0 + y1) / 2])
    pA = p0 + L * np.array([dx, dy])
    pB = p0 - L * np.array([dx, dy])
    line = LineString([tuple(pA), tuple(pB)])
    parts = sops.split(rect, line)
    if len(parts) == 1:
        return rect, Polygon()
    elif len(parts) >= 2:
        return parts.geoms[0], parts.geoms[1]
    else:
        return Polygon(), Polygon()


def export_power_cells_geojson(
    blocks: gpd.GeoDataFrame,
    centers: list[list[float]] | np.ndarray,
    weights: list[float] | np.ndarray,
    state_polygon,
    out_path: str | Path,
) -> None:
    """
    Build convex power-diagram (Laguerre) cells from centers and weights by intersecting half-planes
    and clip by state polygon. Export as GeoJSON for visualization.
    """
    centers = np.asarray(centers, dtype=float)
    weights = np.asarray(weights, dtype=float)
    K = centers.shape[0]
    state_poly = state_polygon
    rect = _big_bounding_rect(state_poly)

    cells = []
    for i in range(K):
        poly = rect
        zi = centers[i]
        for j in range(K):
            if i == j:
                continue
            zj = centers[j]
            # Half-plane for cell i: {x: x·(zj-zi) <= 0.5*(||zj||^2 - wj - (||zi||^2 - wi))}
            n = zj - zi
            a, b = float(n[0]), float(n[1])
            rhs = 0.5 * ((zj[0] ** 2 + zj[1] ** 2) - weights[j] - ((zi[0] ** 2 + zi[1] ** 2) - weights[i]))
            # Split rect by the boundary line and keep the side satisfying a x + b y <= rhs
            left, right = _split_rect_with_line(poly, a, b, rhs)
            # Determine which to keep by centroid test
            cand = []
            for part in (left, right):
                if not part.is_empty:
                    cx, cy = part.representative_point().x, part.representative_point().y
                    if a * cx + b * cy <= rhs + 1e-9:
                        cand.append(part)
            if len(cand) == 0:
                continue
            # Intersect candidate with current poly
            new_poly = cand[0]
            try:
                poly = poly.intersection(new_poly)
            except Exception:
                poly = new_poly
        poly = poly.intersection(state_poly)
        cells.append(poly)

    gdf = gpd.GeoDataFrame({"cluster": list(range(K))}, geometry=cells, crs=blocks.crs)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    gdf.to_file(out_path, driver="GeoJSON")
