from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

import geopandas as gpd
import numpy as np
import pandas as pd
import networkx as nx


def aggregate_blocks_to_tracts(
    blocks: gpd.GeoDataFrame,
    pop_col: str = "POP",
    x_col: str = "x",
    y_col: str = "y",
) -> pd.DataFrame:
    """Aggregate blocks to 2020 tracts with weighted centroids in projected CRS.

    Returns DataFrame with columns: tract_id, POP, x, y
    """
    # Compose tract id
    if not {"STATEFP20", "COUNTYFP20", "TRACTCE20"}.issubset(blocks.columns):
        raise ValueError("Blocks are missing tract identifier columns STATEFP20/COUNTYFP20/TRACTCE20")

    df = blocks[["STATEFP20", "COUNTYFP20", "TRACTCE20", pop_col, x_col, y_col]].copy()
    df["tract_id"] = (
        df["STATEFP20"].astype(str)
        + df["COUNTYFP20"].astype(str)
        + df["TRACTCE20"].astype(str)
    )
    # Weighted centroid
    g = df.groupby("tract_id", sort=False)
    pop = g[pop_col].sum().rename("POP")
    # Avoid division by zero
    wx = (g.apply(lambda d: float((d[x_col] * d[pop_col]).sum())))
    wy = (g.apply(lambda d: float((d[y_col] * d[pop_col]).sum())))
    x = (wx / pop.replace(0, np.nan)).rename("x")
    y = (wy / pop.replace(0, np.nan)).rename("y")
    out = pd.concat([pop, x, y], axis=1).reset_index()
    out[["x", "y"]] = out[["x", "y"]].fillna(0.0)
    return out


def _build_flow_graph(
    tracts: pd.DataFrame,
    centers: np.ndarray,
    target: float,
    cost_scale: float = 1e-6,
) -> nx.DiGraph:
    """Build a min-cost flow graph where supplies are tract populations, demands are target per center.

    Costs are int(cost_scale * w_i * dist2). cost_scale chosen to keep costs in a reasonable int range.
    """
    G = nx.DiGraph()

    # Demands: negative for supply nodes, positive for demand nodes
    # Tracts as supply nodes
    for _, r in tracts.iterrows():
        t_id = f"t:{r['tract_id']}"
        G.add_node(t_id, demand=-int(r["POP"]))

    K = centers.shape[0]
    # Centers as demand nodes (rounded)
    base = int(round(target))
    # Adjust to match total population exactly by distributing rounding residual
    total_pop = int(tracts["POP"].sum())
    demands = np.full(K, base, dtype=int)
    diff = total_pop - demands.sum()
    for i in range(abs(diff)):
        demands[i % K] += 1 if diff > 0 else -1

    for j in range(K):
        c_id = f"c:{j}"
        G.add_node(c_id, demand=int(demands[j]))

    # Edges from tracts to centers with capacities and costs
    # Precompute center squared norms for cost
    cz2 = (centers[:, 0] ** 2 + centers[:, 1] ** 2)
    for _, r in tracts.iterrows():
        t_id = f"t:{r['tract_id']}"
        xi, yi, wi = float(r["x"]), float(r["y"]), float(r["POP"])
        # vectorized costs to each center
        # dist2 = ||x - z||^2
        dist2 = (xi - centers[:, 0]) ** 2 + (yi - centers[:, 1]) ** 2
        # Weighted squared distance
        costs = (wi * dist2) * cost_scale
        # Convert to nonnegative ints
        costs = np.maximum(0.0, costs)
        # Avoid infinities
        costs = np.nan_to_num(costs, nan=1e12, posinf=1e12, neginf=0.0)
        costs_int = costs.astype(np.int64)
        for j in range(K):
            c_id = f"c:{j}"
            # capacity up to the tract population; min-cost flow may split, we'll consolidate later
            G.add_edge(t_id, c_id, weight=int(costs_int[j]), capacity=int(wi))
    return G


def _flows_to_assignment(flow_dict: dict) -> dict:
    """Return a dict tract_id -> center_index as the argmax flow recipient."""
    assign = {}
    for t_node, edges in flow_dict.items():
        if not t_node.startswith("t:"):
            continue
        best_c = None
        best_f = -1
        for c_node, f in edges.items():
            if not c_node.startswith("c:"):
                continue
            if f > best_f:
                best_f = f
                best_c = int(c_node.split(":")[1])
        if best_c is None:
            best_c = 0
        assign[t_node.split(":", 1)[1]] = best_c
    return assign


def _recompute_centers_from_tracts(tracts: pd.DataFrame, assign: dict, K: int) -> np.ndarray:
    centers = np.zeros((K, 2), dtype=float)
    pops = np.zeros(K, dtype=float)
    for _, r in tracts.iterrows():
        k = assign[r["tract_id"]]
        w = float(r["POP"])
        centers[k, 0] += w * float(r["x"])
        centers[k, 1] += w * float(r["y"])
        pops[k] += w
    for k in range(K):
        if pops[k] > 0:
            centers[k] /= pops[k]
    return centers


def _assignment_pop_stats(tracts: pd.DataFrame, assign: dict, K: int) -> np.ndarray:
    pops = np.zeros(K, dtype=float)
    for _, r in tracts.iterrows():
        pops[assign[r["tract_id"]]] += float(r["POP"])
    return pops


def _greedy_rebalance(tracts: pd.DataFrame, assign: dict, centers: np.ndarray, cap: float, tol: float) -> dict:
    """Greedy move tracts from overfull clusters to deficit clusters minimizing delta cost."""
    K = centers.shape[0]
    pops = _assignment_pop_stats(tracts, assign, K)
    target = cap
    max_allowed = (1 + tol) * target
    min_allowed = (1 - tol) * target

    # Build lists
    over = [k for k in range(K) if pops[k] > max_allowed]
    under = [k for k in range(K) if pops[k] < min_allowed]
    if not over or not under:
        return assign

    # Precompute distances for speed
    # For each tract, costs to each center
    t_costs = {}
    for _, r in tracts.iterrows():
        xi, yi, wi = float(r["x"]), float(r["y"]), float(r["POP"])
        dist2 = (xi - centers[:, 0]) ** 2 + (yi - centers[:, 1]) ** 2
        t_costs[r["tract_id"]] = wi * dist2

    # Move until within tolerance or no candidates
    while True:
        moved = False
        # Recompute current over/under with updated pops
        pops = _assignment_pop_stats(tracts, assign, K)
        over = [k for k in range(K) if pops[k] > max_allowed]
        under = [k for k in range(K) if pops[k] < min_allowed]
        if not over or not under:
            break
        # For each overfull cluster, consider its tracts sorted by minimal increase cost to any underfull
        for ko in over:
            # Tracts currently in ko
            tr_in = tracts[tracts["tract_id"].map(assign) == ko]
            # Score moves
            best_tid = None
            best_kd = None
            best_delta = float("inf")
            for _, r in tr_in.iterrows():
                tid = r["tract_id"]
                wi = float(r["POP"])
                cur_cost = t_costs[tid][ko]
                for kd in under:
                    delta = t_costs[tid][kd] - cur_cost
                    if delta < best_delta:
                        best_delta = delta
                        best_tid = tid
                        best_kd = kd
            if best_tid is not None and best_kd is not None:
                # Apply move
                assign[best_tid] = best_kd
                moved = True
        if not moved:
            break
    return assign


def balanced_assign_tracts(
    tracts: pd.DataFrame,
    K: int,
    init_centers: np.ndarray,
    tol: float = 0.01,
    iters: int = 3,
) -> Tuple[dict, np.ndarray]:
    """Iterative min-cost flow + greedy rebalance to assign whole tracts to K clusters within tol.

    Returns (assignment dict tract_id->k, centers (K,2)).
    """
    centers = init_centers.copy()
    cap = float(tracts["POP"].sum()) / K
    for _ in range(iters):
        # Solve min-cost flow (fractional) then round
        G = _build_flow_graph(tracts, centers, cap)
        flow_cost, flow_dict = nx.network_simplex(G)
        assign = _flows_to_assignment(flow_dict)
        # Greedy rebalance to meet tol
        assign = _greedy_rebalance(tracts, assign, centers, cap, tol)
        # Recompute centers from whole-tract assignment
        centers = _recompute_centers_from_tracts(tracts, assign, K)
    return assign, centers

