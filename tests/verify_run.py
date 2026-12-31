"""Independent artifact checks for one completed run and, optionally, its offline replay."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import rasterio
import shapely

ROOT = Path(__file__).resolve().parents[1] / "data"


def read_geo(path):
    metadata = json.loads(pq.read_schema(path).metadata[b"geo"])
    assert metadata["primary_column"] == "geometry"
    frame = pd.read_parquet(path)
    points = shapely.from_wkb(frame.geometry.to_numpy())
    np.testing.assert_allclose(shapely.get_x(points), frame.longitude.to_numpy(float))
    np.testing.assert_allclose(shapely.get_y(points), frame.latitude.to_numpy(float))
    return frame


def verify(run, replay=None):
    report = json.loads((ROOT / "reports" / run / "quality.json").read_bytes())
    cfg = report["settings"]
    stage = ROOT / "staging" / run
    raw = ROOT / "raw" / "runs" / report["raw_run"]
    manifest = json.loads((raw / "manifest.json").read_bytes())
    if replay:
        other = json.loads((ROOT / "reports" / replay / "quality.json").read_bytes())
        assert other["raw_run"] == report["raw_run"] and other["matches"] == report["matches"]
        assert all(v["requests"] == 0 for v in other["sources"].values())
    for name, stats in report["sources"].items():
        assert stats["rows"] == stats["valid"] + stats["invalid"] + stats["duplicates"]
        if stats["invalid"] + stats["duplicates"]:
            bad = pd.read_parquet(ROOT / "quarantine" / run / (name + ".parquet"))
            assert len(bad) == stats["invalid"] + stats["duplicates"] and bad.reason.notna().all()
        for obj in manifest["sources"][name]["objects"]:
            f = ROOT / "raw" / "objects" / name / obj
            assert sha256(f.read_bytes()).hexdigest() == f.stem
        path, = stage.glob(name + "_*.parquet")
        data = read_geo(path)
        assert len(data) == stats["valid"]
        assert data.latitude.between(20, 36).all() and data.longitude.between(-13, -1).all()
        if replay:
            pd.testing.assert_frame_equal(data, read_geo(ROOT / "staging" / replay / path.name))
        if name == "copernicus" and stats["metadata_rows"]:
            for row in pd.read_csv(raw / "copernicus_metadata.csv").itertuples():
                path = ROOT / "raw" / "objects" / name / row.raster
                with rasterio.open(path) as image, rasterio.open(stage / f"ndvi_{path.stem}.tif") as out:
                    assert image.transform == out.transform and image.crs == out.crs
                    scl, b4, b8 = image.read()
                    red = b4 * row.red_scale + row.red_offset
                    nir = b8 * row.nir_scale + row.nir_offset
                    valid = (np.isin(scl, (4, 5)) & (b4 > 0) & (b8 > 0) & (nir >= 0)
                             & (red >= 0) & (nir + red > 0))
                    values = out.read(1)
                    assert np.isnan(values[~valid]).all()
                    np.testing.assert_allclose(values[valid], ((nir - red)[valid] / (nir + red)[valid]),
                                               atol=1e-6)
        if name == "modis":
            assert data.burn_date.dt.day_of_year.eq(data.day_of_year).all()
            assert data.qa.mod(4).eq(3).all()
            assert not data.duplicated(["burn_date", "latitude", "longitude"]).any()
    for name in ("firms_weather_integrated.parquet", "wildfire_environmental_dataset.parquet"):
        full = read_geo(ROOT / "processed" / run / name)
        assert len(full) == report["detections"] == report["sources"]["firms"]["valid"]
        if replay:
            pd.testing.assert_frame_equal(full, read_geo(ROOT / "processed" / replay / name))
    for key, limit in [("open_meteo", cfg["open_km"]), ("nasa_power", cfg["power_km"]),
                       ("copernicus", 0.008), ("modis", cfg["burn_km"])]:
        distance = full[key + "_distance_km"].dropna()
        assert len(distance) == report["matches"][key] and distance.between(0, limit).all()
        subset = full.loc[distance.index]
        if key in ("open_meteo", "nasa_power"):
            assert subset[key + "_time"].eq(subset.fire_time.dt.floor("h")).all()
        elif key == "copernicus":
            assert (subset.fire_time - subset.copernicus_acquired).between(
                pd.Timedelta(0), pd.Timedelta(days=cfg["ndvi_days"])).all()
        else:
            assert subset.modis_burn_date.lt(subset.fire_time.dt.floor("D")).all()
    print(f"Verified {run} | {len(full)} detections | {report['matches']}")
    if replay:
        print(f"All seven tables match offline replay {replay}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--replay")
    arguments = parser.parse_args()
    verify(arguments.run, arguments.replay)
