from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt


def dissolve_optimal_blocks(blocks_assign_path: str | Path, cluster_col: str = "opt_cluster") -> gpd.GeoDataFrame:
    blocks = gpd.read_file(blocks_assign_path)
    if cluster_col not in blocks.columns:
        raise ValueError(f"Missing '{cluster_col}' in {blocks_assign_path}")
    # Ensure numeric cluster id for sorting/coloring
    try:
        blocks[cluster_col] = blocks[cluster_col].astype(int)
    except Exception:
        pass
    dissolved = blocks[[cluster_col, "geometry"]].dissolve(by=cluster_col, as_index=False)
    dissolved = dissolved.sort_values(by=cluster_col).reset_index(drop=True)
    return dissolved


def save_geojson(gdf: gpd.GeoDataFrame, out_path: str | Path) -> None:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    gdf.to_file(out_path, driver="GeoJSON")


def plot_actual_vs_optimal(cd_path: str | Path, optimal_poly: gpd.GeoDataFrame, out_png: str | Path) -> None:
    cd = gpd.read_file(cd_path)
    # Filter to TX if needed
    if "STATEFP" in cd.columns:
        cd = cd[cd["STATEFP"] == "48"]
    # Reproject to match optimal polygons
    if cd.crs != optimal_poly.crs:
        if cd.crs is None:
            cd = cd.set_crs(4326)
        cd = cd.to_crs(optimal_poly.crs)

    fig, axs = plt.subplots(1, 2, figsize=(16, 8))
    ax0, ax1 = axs
    cd.boundary.plot(ax=ax0, linewidth=0.5, color="black")
    cd.plot(ax=ax0, alpha=0.2, edgecolor="black", linewidth=0.3)
    ax0.set_title("Actual CD-118 (TX)")
    ax0.set_axis_off()

    optimal_poly.plot(ax=ax1, column=optimal_poly.columns[0], cmap="tab20", edgecolor="black", linewidth=0.3)
    ax1.set_title("Optimal (Power Diagram, Blocks Dissolved)")
    ax1.set_axis_off()

    # Match extents
    ax1.set_xlim(ax0.get_xlim())
    ax1.set_ylim(ax0.get_ylim())

    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out_png, dpi=200)
    plt.close(fig)

