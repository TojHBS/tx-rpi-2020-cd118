#!/usr/bin/env python3
from __future__ import annotations

import csv
import json
import os
import sys
import time
from pathlib import Path
from typing import Iterable
from urllib.parse import urlencode
from urllib.request import urlopen, Request
import zipfile


BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data" / "raw"


def makedirs() -> None:
    (DATA).mkdir(parents=True, exist_ok=True)


def http_get_json(url: str) -> list:
    with urlopen(Request(url, headers={"User-Agent": "tx-rpi/1.0"})) as r:
        return json.loads(r.read().decode("utf-8"))


def http_download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(Request(url, headers={"User-Agent": "tx-rpi/1.0"})) as r, open(dest, "wb") as f:
        chunk = r.read(8192)
        while chunk:
            f.write(chunk)
            chunk = r.read(8192)


def unzip(zpath: Path, outdir: Path) -> None:
    outdir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zpath, "r") as zf:
        zf.extractall(outdir)


def download_blocks_tx_2020() -> Path:
    url = "https://www2.census.gov/geo/tiger/TIGER2020/TABBLOCK20/tl_2020_48_tabblock20.zip"
    zpath = DATA / "tl_2020_48_tabblock20.zip"
    outdir = DATA / "tl_2020_48_tabblock20"
    if not outdir.exists():
        print(f"Downloading TX 2020 blocks from {url}")
        http_download(url, zpath)
        unzip(zpath, outdir)
    else:
        print("TX 2020 blocks already present")
    return outdir


def download_cd118_tx_2023() -> Path:
    # Prefer TX-only CD118 to reduce size; fallback to US if needed
    urls = [
        "https://www2.census.gov/geo/tiger/TIGER2023/CD/tl_2023_48_cd118.zip",
        "https://www2.census.gov/geo/tiger/TIGER2023/CD/tl_2023_us_cd118.zip",
    ]
    outdir = None
    for url in urls:
        fname = url.rsplit("/", 1)[-1]
        zpath = DATA / fname
        outdir = DATA / fname.replace(".zip", "")
        if outdir.exists():
            print("CD-118 shapefile already present:", outdir)
            return outdir
        try:
            print(f"Downloading CD-118 from {url}")
            http_download(url, zpath)
            unzip(zpath, outdir)
            return outdir
        except Exception as e:
            print(f"  Failed {url}: {e}")
            continue
    raise RuntimeError("Could not download CD-118 shapefile from Census TIGER 2023.")


def fetch_tx_counties() -> list[dict]:
    params = {
        "get": "NAME",
        "for": "county:*",
        "in": "state:48",
    }
    url = f"https://api.census.gov/data/2020/dec/pl?{urlencode(params)}"
    rows = http_get_json(url)
    header, data = rows[0], rows[1:]
    out = []
    for row in data:
        rec = dict(zip(header, row))
        out.append({"state": rec["state"], "county": rec["county"], "name": rec["NAME"]})
    return out


def fetch_tx_tracts(county: str) -> list[str]:
    params = {
        "get": "NAME",
        "for": "tract:*",
        "in": f"state:48+county:{county}",
    }
    url = f"https://api.census.gov/data/2020/dec/pl?{urlencode(params)}"
    rows = http_get_json(url)
    header, data = rows[0], rows[1:]
    out = []
    for row in data:
        rec = dict(zip(header, row))
        out.append(rec["tract"])
    return out


def fetch_pl_blocks_tx(out_csv: Path) -> Path:
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    counties = fetch_tx_counties()
    print(f"Fetching P1_001N for {len(counties)} counties (blocks)")
    with open(out_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["GEOID", "P1_001N"])  # block GEOID, total population
        for i, c in enumerate(counties, 1):
            tracts = fetch_tx_tracts(c["county"])
            for t in tracts:
                params = {
                    "get": "P1_001N,state,county,tract,block",
                    "for": "block:*",
                    "in": f"state:{c['state']}+county:{c['county']}+tract:{t}",
                }
                url = f"https://api.census.gov/data/2020/dec/pl?{urlencode(params)}"
                rows = http_get_json(url)
                header, data = rows[0], rows[1:]
                idx = {k: header.index(k) for k in ["P1_001N", "state", "county", "tract", "block"]}
                for r in data:
                    state = r[idx["state"]]
                    county = r[idx["county"]]
                    tract = r[idx["tract"]]
                    block = r[idx["block"]]
                    geoid = f"{state}{county}{tract}{block}"
                    pop = r[idx["P1_001N"]]
                    w.writerow([geoid, pop])
                time.sleep(0.1)
            if i % 10 == 0:
                print(f"  {i}/{len(counties)} counties fetched (all tracts)...")
            time.sleep(0.2)  # be gentle to API
    return out_csv


def main() -> None:
    makedirs()
    blocks_dir = download_blocks_tx_2020()
    cd_dir = download_cd118_tx_2023()
    pl_csv = DATA / "tx_pl94_2020_blocks.csv"
    if not pl_csv.exists():
        fetch_pl_blocks_tx(pl_csv)
    else:
        print("PL 94-171 block CSV already present")

    manifest = {
        "blocks": str(blocks_dir),
        "cd118": str(cd_dir),
        "pl_csv": str(pl_csv),
    }
    (DATA / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print("Manifest written to", DATA / "manifest.json")


if __name__ == "__main__":
    main()
