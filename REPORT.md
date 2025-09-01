Texas Relative Proximity Index (RPI) — 2020 Blocks, CD‑118

Summary

- Goal: Compute the Relative Proximity Index (RPI) for Texas congressional districts (CD‑118) using 2020 census blocks for both the actual plan (numerator) and an optimally compact partition (denominator), following Fryer & Holden (2009).
- Result: Balanced RPI = 2.296195. Pop balance per optimal district within ±0.65% of the ideal.
- Outputs: Balanced metrics, dissolved optimal polygons, and a side‑by‑side map.

Data

- 2020 Census blocks (Texas): TIGER/Line `tl_2020_48_tabblock20` (includes `POP20` and geometries)
- Congressional Districts 118: TIGER/Line `tl_2023_48_cd118`
- CRS: EPSG:3083 (Texas Centric Albers Equal Area) for distance calculations

Method

- RPI definition: Sum of within‑district squared distances between voters (blocks weighted by population), divided by the minimum achievable under any equal‑population partition; higher = less compact; 1.0 = maximally compact.
- Numerator (actual plan):
  - Assign each block to its current CD‑118 district via spatial join.
  - Compute per‑district weighted centroid and SSE; use identity PairwiseSum = 2·W·SSE.
  - Sum over 38 districts for numerator.
- Denominator (optimal plan, balanced):
  - Aggregate blocks → tracts with weighted centroids/pop.
  - Initialize 38 “sites” from current districts’ weighted centroids.
  - Balanced assignment at tract level: min‑cost flow (fractional) then whole‑tract rounding with greedy rebalancing to hit capacity within tolerance (±1%).
  - Map tract assignment back to blocks; compute 2·W·SSE on blocks and sum for denominator.
  - Dissolve block assignments to 38 polygons for visualization.

Decisions

- Resolution: Blocks for both numerator and denominator metrics (as requested); tracts used only to stabilize capacity balancing (whole‑tract assignment), then mapped to blocks.
- Distance: Euclidean in EPSG:3083 to align with squared‑distance RPI.
- Equality constraint: ±1% target at tracts stage; achieved ±0.65% final by greedy rebalancing.
- Power diagram export: Skipped convex cell export due to geometry degeneracies; dissolved polygons from block assignment used for maps.

Results

- Numerator: 3.1780177042099315e+23
- Balanced denominator: 1.3840362391011792e+23
- RPI (balanced): 2.296195
- Population balance (ideal 766,986.97): min 762,146; max 772,005; max rel dev 0.00654

Outputs

- Balanced
  - `outputs_balanced/rpi.json` — final RPI (balanced)
  - `outputs_balanced/denominator.json` — per‑cluster metrics + denominator
  - `outputs_balanced/optimal_cd_blocks.geojson` — block→optimal cluster (large)
  - `outputs_balanced/optimal_dissolved.geojson` — 38 dissolved polygons (map‑ready)
  - `outputs_balanced/actual_vs_optimal.png` — side‑by‑side map
  - `outputs_balanced/numerator.json` — copied numerator for completeness
- Archived (unbalanced baseline for reference)
  - `archive/unbalanced/` — unbalanced denominator/RPI and large block assignment

Limitations

- Population equality: Achieved within tolerance at whole‑tract granularity, then applied to blocks; strict contiguity was not explicitly enforced (matching the paper’s objective focus), though dissolved outputs appear compact and largely contiguous.
- Power diagram geometry: We used balanced tract assignment as a surrogate for the capacity‑constrained Laguerre (power) tessellation; direct convex cell export was unstable due to degeneracies.
- Metric assumptions: Squared Euclidean distances in a projected CRS; alternative metrics (e.g., driving distance or community‑of‑interest measures) would change results.
- Data fidelity: Block centroids represent people’s locations within blocks; within‑block distribution is assumed uniform for the purpose of distances.

Reproduce

- Install: `pip install -r requirements.txt`
- Download data: `python scripts/download_data.py`
- Numerator: `python -m src.cli numerator --blocks data/raw/tl_2020_48_tabblock20/tl_2020_48_tabblock20.shp --pl data/raw/tx_pl94_2020_blocks.csv --cd data/raw/tl_2023_48_cd118/tl_2023_48_cd118.shp --statefp 48 --out outputs/numerator.json`
- Balanced optimal: `python -m src.cli optimize-balanced --blocks data/raw/tl_2020_48_tabblock20/tl_2020_48_tabblock20.shp --pl data/raw/tx_pl94_2020_blocks.csv --cd data/raw/tl_2023_48_cd118/tl_2023_48_cd118.shp --statefp 48 --tol 0.01 --iters 3 --out-dir outputs_balanced/`
- RPI: `python -m src.cli rpi --numerator outputs_balanced/numerator.json --denominator outputs_balanced/denominator.json --out outputs_balanced/rpi.json`

Next Improvements

- Robust Laguerre cell export for convex optimal polygons (power diagram) and optional explicit contiguity enforcement.
- Tighter population tolerance (e.g., ±0.1%) and additional convergence checks.
- Smaller vector outputs (GeoPackage/Parquet) for sharing; optional per‑district shape metrics.

