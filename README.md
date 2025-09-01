Texas RPI (Relative Proximity Index) — 2020 blocks, CD-118

Overview

This repo computes the Relative Proximity Index (RPI) for Texas congressional districts (CD-118) using 2020 census blocks for both the actual plan (numerator) and an optimal compactness plan via a power-diagram-based algorithm (denominator), following Fryer & Holden (2009).

What it does

- Loads 2020 census blocks for Texas with total population.
- Loads latest congressional districts (CD-118) for Texas.
- Computes the RPI numerator from weighted within-district squared distances.
- Approximates the maximally compact partition using capacity-constrained power diagrams:
  - Alternates between block assignment by power distance and re-centering site locations.
  - Adjusts site weights to meet equal population per district (semi-discrete OT subgradient).
  - Exports convex power-diagram polygons and a block-to-district assignment.
- Computes the RPI denominator on blocks using the optimized assignment.

Data you need (local paths)

- 2020 Texas blocks (TIGER/Line): tl_2020_48_tabblock20.shp (and sidecars)
- 2020 PL 94-171 population (TX): CSV or GeoDataFrame with total pop per block (P1_001N)
- Congressional districts 118 (TIGER/Line): tl_2023_us_cd118.shp (filter STATEFP='48')

Recommended CRS: EPSG:3083 (Texas Centric Albers Equal Area) for distance calculations.

Install

1) Python 3.11 and GDAL/GEOS/Proj stack
2) pip install -r requirements.txt (or install the listed packages)

Usage

1) Compute numerator from actual plan:
   python -m src.cli numerator \
     --blocks /path/to/tl_2020_48_tabblock20.shp \
     --pl /path/to/tx_pl94_2020_blocks.csv \
     --cd /path/to/tl_2023_us_cd118.shp \
     --statefp 48 \
     --out outputs/numerator.json

2) Optimize denominator (power-diagram, blocks):
   python -m src.cli optimize \
     --blocks /path/to/tl_2020_48_tabblock20.shp \
     --pl /path/to/tx_pl94_2020_blocks.csv \
     --cd /path/to/tl_2023_us_cd118.shp \
     --statefp 48 \
     --max-iter 30 \
     --tol 0.001 \
     --out-dir outputs/

3) Compute RPI from saved numerator and denominator:
   python -m src.cli rpi \
     --numerator outputs/numerator.json \
     --denominator outputs/denominator.json \
     --out outputs/rpi.json

Outputs

- outputs/numerator.json: numerator and per-district metrics for the actual plan
- outputs/denominator.json: denominator and per-cluster metrics for the optimal plan
- outputs/optimal_cd_blocks.geojson: block assignments (optimal)
- outputs/optimal_power_cells.geojson: convex polygons (power cells) for visualization

Notes and performance

- Blocks: ~1M points; 64GB RAM is sufficient. Vectorized numpy assignment (N×K distances) uses a few hundred MB.
- Assignment is power-distance: argmin_j(||x − z_j||^2 − w_j). Weights w_j are updated by subgradient to match capacities.
- For exact capacities on coarse units, a tract-level min-cost flow fallback is provided; blocks then follow the resulting power cells.
- Distances are computed in EPSG:3083; do not use geographic (lat/lon) for distance.

Caveats

- The subgradient balancing on discrete masses can require multiple iterations; tolerances are configurable.
- Power-cell export uses half-plane intersections; the polygons are convex by construction.
- This replicates the approach in the paper conceptually; implementation choices (inits/stepsizes) can affect speed.

