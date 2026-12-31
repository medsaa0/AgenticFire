"""Derive NDVI and historical burn observations from archived satellite inputs."""
from datetime import date, timedelta
from hashlib import sha256
from types import SimpleNamespace
import json
import re

import numpy as np
import pandas as pd
from pyproj import Transformer
import rasterio

from utils.api_helpers import require
from utils.config import BBOX
from ingestion.modis import BANDS

SINUSOIDAL = "+proj=sinu +R=6371007.181 +units=m +no_defs"
FROM_MODIS = Transformer.from_crs(SINUSOIDAL, "EPSG:4326", always_xy=True)


def verified(folder, name):
    require(re.fullmatch(r"[0-9a-f]{64}\.(tif|json)", name), "Bad object name")
    path = folder / name
    require(sha256(path.read_bytes()).hexdigest() == path.stem, "Source checksum failed")
    return path


def ndvi(red, nir, scl):
    red, nir = np.asarray(red, float), np.asarray(nir, float)
    valid = np.isin(scl, [4, 5]) & (red >= 0) & (nir >= 0) & (nir + red > 0)
    return np.divide(nir - red, nir + red, out=np.full(red.shape, np.nan, dtype="float32"), where=valid)


def vegetation(meta, fires, folder, stage, stats):
    path = verified(folder, meta.raster)
    with rasterio.open(path) as src:
        require(src.crs and src.res == (10, 10) and src.descriptions == ("SCL", "B04", "B08")
                and src.tags()["scene_id"] == meta.scene_id, "Inconsistent Sentinel raster")
        scl, red, nir = src.read()
        values = ndvi(red * meta.red_scale + meta.red_offset, nir * meta.nir_scale + meta.nir_offset, scl)
        values[(red == 0) | (nir == 0)] = np.nan
        stats["masked_pixels"] += int(np.isnan(values).sum())
        stats["usable_pixels"] += int(np.isfinite(values).sum())
        name = f"ndvi_{path.stem}.tif"
        profile = dict(src.profile, count=1, dtype="float32", nodata=np.nan,
                       tiled=True, blockxsize=128, blockysize=128)
        with rasterio.open(stage / name, "w", **profile) as dst:
            dst.write(values, 1)
            dst.set_band_description(1, "NDVI")
            dst.update_tags(**src.tags())
        project = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
        inverse = Transformer.from_crs(src.crs, "EPSG:4326", always_xy=True)
        targets = set(fires[["latitude", "longitude"]].itertuples(index=False, name=None))
        targets.add((meta.latitude, meta.longitude))
        for lat, lon in sorted(targets):
            r, c = src.index(*project.transform(lon, lat))
            if 0 <= r < src.height and 0 <= c < src.width:
                x, y = inverse.transform(*src.xy(r, c))
                yield dict(**{**vars(meta), "latitude": y, "longitude": x},
                           target_lat=lat, target_lon=lon, scl=scl[r, c],
                           ndvi=values[r, c], ndvi_file=name)


def burned(meta, folder, stats):
    payload = json.loads(verified(folder, meta.subset).read_bytes())
    height, width = int(payload["nrows"]), int(payload["ncols"])
    step = float(payload["cellsize"])
    require(0 < width <= 501 and 0 < height <= 501 and abs(step - 463.3127165) < 0.001,
            "Invalid MODIS grid")
    bands = {s["band"]: np.asarray(s["data"]).reshape(height, width)
             for s in payload["subset"] if s["calendar_date"] == meta.month and s["band"] in BANDS}
    days, uncertainty, qa = (bands[b] for b in BANDS)
    require(np.issubdtype(days.dtype, np.integer), "Invalid Burn_Date type")
    stats["unburned_pixels"] += int((days == 0).sum())
    stats["water_or_unmapped_pixels"] += int(np.isin(days, [-1, -2]).sum())
    r, c = np.where(~np.isin(days, [-2, -1, 0]))
    # Lower-left edges are rounded to centimetres by ORNL. Snap to native
    # grid indices so that overlapping requests agree on each pixel centre.
    col0 = round(float(payload["xllcorner"]) / step)
    row0 = round(float(payload["yllcorner"]) / step)
    x = (col0 + c + 0.5) * step
    y = (row0 + height - r - 0.5) * step
    lon, lat = FROM_MODIS.transform(x, y)
    origin = date.fromisoformat(meta.month).replace(month=1)
    west, south, east, north = BBOX
    for i, (row, col) in enumerate(zip(r, c)):
        if not (west <= lon[i] <= east and south <= lat[i] <= north):
            stats["outside_bbox"] += 1
            continue
        day = int(days[row, col])
        burn = origin + timedelta(days=day - 1) if 1 <= day <= 366 else None
        yield dict(**{**vars(meta), "latitude": round(float(lat[i]), 6),
                      "longitude": round(float(lon[i]), 6)},
                   burn_date=burn.isoformat() if burn else None, day_of_year=day,
                   qa=qa[row, col], uncertainty_days=uncertainty[row, col])


def extract(source, metadata, fires, client, stage):
    stats = dict(masked_pixels=0, usable_pixels=0) if source == "copernicus" else dict(
        unburned_pixels=0, water_or_unmapped_pixels=0, outside_bbox=0)
    rows = []
    for item in metadata.to_dict("records"):
        meta = SimpleNamespace(**item)
        with client.attempt(str(item.get("raster", item.get("subset", "metadata")))):
            if source == "copernicus":
                records = vegetation(meta, fires, client.folder, stage, stats)
            else:
                records = burned(meta, client.folder, stats)
            rows.extend(list(records))
    return pd.DataFrame(rows), stats
