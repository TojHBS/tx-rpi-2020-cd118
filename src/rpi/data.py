from __future__ import annotations

from pathlib import Path
from typing import Optional

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point


def _coerce_path(p: str | Path) -> Path:
    return Path(p).expanduser().resolve()


def load_blocks_with_pop(blocks_path: str | Path, pl_csv_path: str | Path, statefp: str = "48",
                         pop_col_pl: str = "P1_001N", pl_geo_col: str = "GEOID") -> gpd.GeoDataFrame:
    """
    Load TX 2020 blocks and join total population from PL 94-171.

    Expects the block GeoDataFrame to include a GEOID-like field (e.g., GEOID20) that matches or can be transformed
    to the PL table GEOID. Adjust below if your PL table uses different columns.
    """
    blocks_path = _coerce_path(blocks_path)
    pl_csv_path = _coerce_path(pl_csv_path)

    gdf = gpd.read_file(blocks_path)
    # Filter to state
    if "STATEFP20" in gdf.columns:
        gdf = gdf[gdf["STATEFP20"] == str(statefp)]
    elif "STATEFP" in gdf.columns:
        gdf = gdf[gdf["STATEFP"] == str(statefp)]

    # Derive GEOID key
    geoid_block_col: Optional[str] = None
    for cand in ("GEOID20", "GEOID"):
        if cand in gdf.columns:
            geoid_block_col = cand
            break
    if geoid_block_col is None:
        raise ValueError("Could not find GEOID column in blocks shapefile")

    # Prefer in-file population if present
    if "POP20" in gdf.columns:
        gdf = gdf.rename(columns={"POP20": "POP"})
        gdf["POP"] = gdf["POP"].fillna(0).astype(int)
    else:
        pl = pd.read_csv(pl_csv_path, dtype={pl_geo_col: str})
        if pop_col_pl not in pl.columns:
            raise ValueError(f"PL table missing population column: {pop_col_pl}")
        # Align GEOIDs
        pl = pl[[pl_geo_col, pop_col_pl]].rename(columns={pl_geo_col: geoid_block_col, pop_col_pl: "POP"})
        gdf = gdf.merge(pl, on=geoid_block_col, how="left")
        gdf["POP"] = gdf["POP"].fillna(0).astype(int)

    # Compute centroids for coordinates (later projected)
    # Use geometry centroid rather than INTPT* if not present
    if "INTPTLON20" in gdf.columns and "INTPTLAT20" in gdf.columns:
        gdf["x"] = gdf["INTPTLON20"].astype(float)
        gdf["y"] = gdf["INTPTLAT20"].astype(float)
        # Ensure geometry exists; if missing, build point geom from INTPT*
        if gdf.geometry.is_empty.any():
            gdf = gdf.set_geometry(gpd.points_from_xy(gdf["x"], gdf["y"], crs=4326))
    else:
        # fallback to centroid
        cent = gdf.geometry.centroid
        gdf["x"] = cent.x
        gdf["y"] = cent.y

    return gdf


def load_cd(cd_path: str | Path, statefp: str = "48") -> gpd.GeoDataFrame:
    cd_path = _coerce_path(cd_path)
    gdf = gpd.read_file(cd_path)
    # Filter to TX
    if "STATEFP" in gdf.columns:
        gdf = gdf[gdf["STATEFP"] == str(statefp)]
    elif "STUSPS" in gdf.columns:
        gdf = gdf[gdf["STUSPS"] == "TX"]
    # Normalize district column
    for cand in ("CD118", "CD118FP", "CD116", "CD115", "CD", "DISTRICT"):
        if cand in gdf.columns:
            gdf = gdf.rename(columns={cand: "DISTRICT"})
            break
    if "DISTRICT" not in gdf.columns:
        raise ValueError("District column not found in CD layer")
    # Ensure district is string label (01, 02, ...)
    gdf["DISTRICT"] = gdf["DISTRICT"].astype(str)
    return gdf[["DISTRICT", "geometry"]]


def to_equal_area(gdf: gpd.GeoDataFrame, epsg: int = 3083) -> gdf.__class__:
    if gdf.crs is None:
        # assume input is lon/lat
        gdf = gdf.set_crs(4326)
    g2 = gdf.to_crs(epsg)
    # update x,y columns if present
    if "x" in g2.columns and "y" in g2.columns:
        cent = g2.geometry.representative_point()
        g2["x"] = cent.x
        g2["y"] = cent.y
    return g2


def assign_blocks_to_districts(blocks: gpd.GeoDataFrame, cd: gpd.GeoDataFrame,
                               district_col: str = "DISTRICT") -> gpd.GeoDataFrame:
    """Spatial join to tag each block with its current district."""
    # Using centroids for speed/stability
    pts = blocks.copy()
    if pts.crs is None:
        pts = pts.set_crs(cd.crs)
    pts_cent = gpd.GeoDataFrame(pts.drop(columns="geometry"), geometry=pts.geometry.centroid, crs=pts.crs)
    joined = gpd.sjoin(pts_cent, cd[[district_col, "geometry"]], how="left", predicate="within")
    if joined[district_col].isna().any():
        # Fallback: nearest join for any missing
        missing = joined[joined[district_col].isna()].index
        if len(missing) > 0:
            near = gpd.sjoin_nearest(pts_cent.loc[missing], cd[[district_col, "geometry"]], how="left")
            joined.loc[missing, district_col] = near[district_col].values
    blocks[district_col] = joined[district_col].values
    return blocks
