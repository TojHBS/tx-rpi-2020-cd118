import argparse
import json
from pathlib import Path

from src.rpi.data import load_blocks_with_pop, load_cd, to_equal_area, assign_blocks_to_districts
from src.rpi.metrics import compute_district_metrics, sum_pairwise_total_from_metrics
from src.rpi.optimize import optimize_power_diagram_blocks, export_power_cells_geojson
from src.rpi.viz import dissolve_optimal_blocks, save_geojson, plot_actual_vs_optimal
from src.rpi.balance import aggregate_blocks_to_tracts, balanced_assign_tracts
import numpy as np
from src.rpi.viz import dissolve_optimal_blocks, save_geojson, plot_actual_vs_optimal


def cmd_numerator(args: argparse.Namespace) -> None:
    blocks = load_blocks_with_pop(args.blocks, args.pl, statefp=args.statefp)
    blocks = to_equal_area(blocks, epsg=3083)
    cd = load_cd(args.cd, statefp=args.statefp)
    cd = to_equal_area(cd, epsg=3083)
    blocks = assign_blocks_to_districts(blocks, cd)

    metrics = compute_district_metrics(
        blocks,
        district_col=args.district_col,
        pop_col=args.pop_col,
        x_col=args.x_col,
        y_col=args.y_col,
    )
    numerator = sum_pairwise_total_from_metrics(metrics)
    out = {
        "numerator": numerator,
        "district_metrics": metrics,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out))
    print(f"Wrote numerator to {args.out}")


def cmd_optimize(args: argparse.Namespace) -> None:
    blocks = load_blocks_with_pop(args.blocks, args.pl, statefp=args.statefp)
    blocks = to_equal_area(blocks, epsg=3083)
    cd = load_cd(args.cd, statefp=args.statefp)
    cd = to_equal_area(cd, epsg=3083)

    # Initialize centers from actual districts
    blocks = assign_blocks_to_districts(blocks, cd)

    result = optimize_power_diagram_blocks(
        blocks,
        district_col=args.district_col,
        pop_col=args.pop_col,
        x_col=args.x_col,
        y_col=args.y_col,
        max_iter=args.max_iter,
        lr=args.lr,
        tol=args.tol,
        seed=args.seed,
    )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # Save denominator
    denom = {
        "denominator": result["pairwise_total"],
        "metrics": result["metrics"],
        "centers": result["centers"],
        "weights": result["weights"],
    }
    (out_dir / "denominator.json").write_text(json.dumps(denom))
    print(f"Wrote denominator to {out_dir / 'denominator.json'}")

    # Export block assignment
    blocks_out = blocks.copy()
    blocks_out["opt_cluster"] = result["assignment"]
    try:
        blocks_out[["opt_cluster", args.pop_col, args.x_col, args.y_col, "geometry"]].to_file(
            out_dir / "optimal_cd_blocks.geojson", driver="GeoJSON"
        )
    except Exception as e:
        print(f"Warning: failed to write blocks GeoJSON: {e}")

    # Export power cells as convex polygons (for visualization)
    try:
        export_power_cells_geojson(
            blocks_out,
            centers=result["centers"],
            weights=result["weights"],
            state_polygon=cd.unary_union,
            out_path=out_dir / "optimal_power_cells.geojson",
        )
    except Exception as e:
        print(f"Warning: failed to export power cells: {e}")


def cmd_rpi(args: argparse.Namespace) -> None:
    numerator = json.loads(Path(args.numerator).read_text())["numerator"]
    denominator = json.loads(Path(args.denominator).read_text())["denominator"]
    rpi = numerator / denominator
    out = {"rpi": rpi, "numerator": numerator, "denominator": denominator}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out))
    print(f"RPI: {rpi:.6f} (saved to {args.out})")


def main() -> None:
    p = argparse.ArgumentParser(prog="rpi")
    sub = p.add_subparsers(dest="cmd", required=True)

    pn = sub.add_parser("numerator")
    pn.add_argument("--blocks", required=True)
    pn.add_argument("--pl", required=True)
    pn.add_argument("--cd", required=True)
    pn.add_argument("--statefp", default="48")
    pn.add_argument("--district-col", dest="district_col", default="DISTRICT")
    pn.add_argument("--pop-col", dest="pop_col", default="POP")
    pn.add_argument("--x-col", dest="x_col", default="x")
    pn.add_argument("--y-col", dest="y_col", default="y")
    pn.add_argument("--out", required=True)
    pn.set_defaults(func=cmd_numerator)

    po = sub.add_parser("optimize")
    po.add_argument("--blocks", required=True)
    po.add_argument("--pl", required=True)
    po.add_argument("--cd", required=True)
    po.add_argument("--statefp", default="48")
    po.add_argument("--district-col", dest="district_col", default="DISTRICT")
    po.add_argument("--pop-col", dest="pop_col", default="POP")
    po.add_argument("--x-col", dest="x_col", default="x")
    po.add_argument("--y-col", dest="y_col", default="y")
    po.add_argument("--max-iter", type=int, default=30)
    po.add_argument("--lr", type=float, default=0.5)
    po.add_argument("--tol", type=float, default=0.001)
    po.add_argument("--seed", type=int, default=0)
    po.add_argument("--out-dir", required=True)
    po.set_defaults(func=cmd_optimize)

    pr = sub.add_parser("rpi")
    pr.add_argument("--numerator", required=True)
    pr.add_argument("--denominator", required=True)
    pr.add_argument("--out", required=True)
    pr.set_defaults(func=cmd_rpi)

    # Optimization with balanced tract assignment
    pob = sub.add_parser("optimize-balanced")
    pob.add_argument("--blocks", required=True)
    pob.add_argument("--pl", required=True)
    pob.add_argument("--cd", required=True)
    pob.add_argument("--statefp", default="48")
    pob.add_argument("--district-col", dest="district_col", default="DISTRICT")
    pob.add_argument("--pop-col", dest="pop_col", default="POP")
    pob.add_argument("--x-col", dest="x_col", default="x")
    pob.add_argument("--y-col", dest="y_col", default="y")
    pob.add_argument("--tol", type=float, default=0.01)
    pob.add_argument("--iters", type=int, default=4)
    pob.add_argument("--out-dir", required=True)
    def _cmd_opt_bal(args: argparse.Namespace) -> None:
        blocks = load_blocks_with_pop(args.blocks, args.pl, statefp=args.statefp)
        blocks = to_equal_area(blocks, epsg=3083)
        cd = load_cd(args.cd, statefp=args.statefp)
        cd = to_equal_area(cd, epsg=3083)
        blocks = assign_blocks_to_districts(blocks, cd)

        # Aggregate to tracts
        tracts = aggregate_blocks_to_tracts(blocks, pop_col=args.pop_col, x_col=args.x_col, y_col=args.y_col)
        # Init centers from actual districts (tract-weighted)
        # Reuse block-level weighted centroids per district
        init_centers = []
        for d, grp in blocks.groupby(args.district_col):
            w = grp[args.pop_col].to_numpy(float)
            x = grp[args.x_col].to_numpy(float)
            y = grp[args.y_col].to_numpy(float)
            W = w.sum()
            if W <= 0:
                init_centers.append([x.mean(), y.mean()])
            else:
                init_centers.append([(x * w).sum() / W, (y * w).sum() / W])
        init_centers = np.array(init_centers, dtype=float)

        assign_map, centers = balanced_assign_tracts(tracts, K=init_centers.shape[0], init_centers=init_centers, tol=args.tol, iters=args.iters)

        # Apply tract assignment to blocks
        # Build tract_id on blocks
        blocks["tract_id"] = (
            blocks["STATEFP20"].astype(str)
            + blocks["COUNTYFP20"].astype(str)
            + blocks["TRACTCE20"].astype(str)
        )
        blocks["opt_cluster"] = blocks["tract_id"].map(assign_map).astype(int)

        # Compute denominator on blocks
        pseudo = blocks.copy()
        pseudo["DISTRICT"] = blocks["opt_cluster"].astype(int)
        metrics = compute_district_metrics(pseudo, district_col="DISTRICT", pop_col=args.pop_col, x_col=args.x_col, y_col=args.y_col)
        pairwise_total = sum_pairwise_total_from_metrics(metrics)

        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        denom = {
            "denominator": pairwise_total,
            "metrics": metrics,
        }
        (out_dir / "denominator.json").write_text(json.dumps(denom))
        # Save blocks assignment and dissolved polygons + PNG
        bpath = out_dir / "optimal_cd_blocks.geojson"
        blocks[["opt_cluster", args.pop_col, args.x_col, args.y_col, "geometry"]].to_file(bpath, driver="GeoJSON")
        opt_poly = dissolve_optimal_blocks(bpath)
        save_geojson(opt_poly, out_dir / "optimal_dissolved.geojson")
        plot_actual_vs_optimal(args.cd, opt_poly, out_dir / "actual_vs_optimal.png")
        print(f"Wrote denominator and visualization to {out_dir}")
    pob.set_defaults(func=_cmd_opt_bal)

    # Visualization only
    pv = sub.add_parser("viz")
    pv.add_argument("--blocks-assign", default="outputs/optimal_cd_blocks.geojson")
    pv.add_argument("--cd", required=True)
    pv.add_argument("--out-polygons", default="outputs/optimal_dissolved.geojson")
    pv.add_argument("--out-png", default="outputs/actual_vs_optimal.png")
    def _cmd_viz(args: argparse.Namespace) -> None:
        opt_poly = dissolve_optimal_blocks(args.blocks_assign)
        save_geojson(opt_poly, args.out_polygons)
        plot_actual_vs_optimal(args.cd, opt_poly, args.out_png)
        print(f"Wrote {args.out_polygons} and {args.out_png}")
    pv.set_defaults(func=_cmd_viz)

    # Visualization: dissolve and side-by-side map
    pv = sub.add_parser("viz")
    pv.add_argument("--blocks-assign", default="outputs/optimal_cd_blocks.geojson")
    pv.add_argument("--cd", required=True)
    pv.add_argument("--out-polygons", default="outputs/optimal_dissolved.geojson")
    pv.add_argument("--out-png", default="outputs/actual_vs_optimal.png")
    def _cmd_viz(args: argparse.Namespace) -> None:
        opt_poly = dissolve_optimal_blocks(args.blocks_assign)
        save_geojson(opt_poly, args.out_polygons)
        plot_actual_vs_optimal(args.cd, opt_poly, args.out_png)
        print(f"Wrote {args.out_polygons} and {args.out_png}")
    pv.set_defaults(func=_cmd_viz)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
