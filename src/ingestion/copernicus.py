"""CDSE STAC discovery and product-verified windows from the public Sentinel COG mirror."""
from datetime import timedelta
from hashlib import sha256
from io import RawIOBase
import logging
import re

import numpy as np
import pandas as pd
import rasterio
import rasterio.warp
from rasterio.io import MemoryFile
from rasterio.windows import Window

from utils.api_helpers import DataError, require

API = "https://stac.dataspace.copernicus.eu/v1/search"
COGS = "https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs"


class RangeFile(RawIOBase):
    """Seekable HTTPS ranges for GDAL, using the same TLS trust and retries as STAC."""
    def __init__(self, client, url):
        self.client, self.url = client, url
        self.pos = 0
        self.header = self.block(0, 65535)

    def block(self, start, end):
        response = self.client.request(self.url, headers={"Range": f"bytes={start}-{end}"})
        cr = response.headers.get("Content-Range", "")
        require(response.status_code == 206 and cr.startswith(f"bytes {start}-")
                and len(response.content) == end - start + 1, "Invalid TIFF range")
        self.size = int(cr.split("/")[-1])
        return response.content

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = (0, self.pos, self.size)[whence] + offset
        return self.pos

    def readable(self):
        return True

    def seekable(self):
        return True

    def read(self, size=-1):
        start = self.pos
        end = self.size if size < 0 else min(self.size, start + size)
        if end <= start:
            return b""
        self.pos = end
        if end <= len(self.header):
            return self.header[start:end]
        return self.block(start, end - 1)


def read_band(client, asset, point, resolution):
    url = asset["href"]
    require(url.startswith(COGS + "/") and url.endswith(".tif"), "Unexpected Sentinel asset")
    handle = RangeFile(client, url)

    def opener(path, mode="rb"):
        if not str(path).endswith("band.tif"):
            raise FileNotFoundError(path)
        handle.seek(0)
        return handle

    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"), rasterio.open(
        "band.tif", opener=opener, driver="GTiff"
    ) as src:
        require(src.crs and src.crs.is_projected and src.res == (resolution, resolution),
                "Unexpected source CRS or pixel spacing")
        lat, lon = point
        x, y = rasterio.warp.transform("EPSG:4326", src.crs, [lon], [lat])
        row, col = src.index(x[0], y[0])
        # Align with the 20 m SCL lattice before nearest-neighbour expansion.
        n = 1280 // resolution
        step = 20 // resolution
        require(0 <= row < src.height and 0 <= col < src.width, "Target outside tile")
        left = min(max(0, col // step * step - n // 2), src.width - n)
        top = min(max(0, row // step * step - n // 2), src.height - n)
        window = Window(left, top, n, n)
        array = src.read(1, window=window, out_shape=(128, 128))
        transform = src.window_transform(window) @ rasterio.Affine.scale(n / 128)
        return array, transform, src.crs


def mirror_item(client, scene):
    product = scene["id"].removesuffix(".SAFE")
    parts = product.split("_")
    require(len(parts) == 7 and re.fullmatch(r"S2[A-D]", parts[0])
            and re.fullmatch(r"T\d{2}[A-Z]{3}", parts[5]), "Invalid Sentinel product ID")
    tile = parts[5][1:]
    day = parts[2][:8]
    for seq in (0, 1):
        name = f"{parts[0]}_{tile}_{day}_{seq}_L2A"
        base = f"{COGS}/{tile[:2]}/{tile[2]}/{tile[3:]}/{day[:4]}/{int(day[4:6])}/{name}"
        try:
            item = client.fetch(f"{base}/{name}.json", ttl=86400 * 90)
        except DataError as exc:
            if str(exc) == "HTTP 404":
                continue
            raise
        if item["properties"]["s2:product_uri"].removesuffix(".SAFE") == product:
            return item
    client.note(product, "Matching product missing on public mirror")
    return None


def chip(client, scene, point):
    item = mirror_item(client, scene)
    if item is None:
        return None
    props = item["properties"]
    row = dict(scene_id=scene["id"], acquired=props["datetime"], catalog_time=scene["properties"]["datetime"],
               cloud_percent=props["eo:cloud_cover"], latitude=point[0], longitude=point[1],
               resolution_m=10, cog_id=item["id"])
    data = []
    for band, resolution in (("scl", 20), ("red", 10), ("nir", 10)):
        asset = item["assets"][band]
        arr, grid, crs = read_band(client, asset, point, resolution)
        if band == "scl":
            transform, projection = grid, crs
            x, y = rasterio.warp.transform("EPSG:4326", crs, [point[1]], [point[0]])
            r, c = rasterio.transform.rowcol(grid, x[0], y[0])
            if arr[r, c] not in (4, 5):
                client.note(scene["id"], "No clear land at target")
                return None
        else:
            require(transform.almost_equals(grid) and crs == projection, "Misaligned Sentinel bands")
            meta = asset["raster:bands"][0]
            row[band + "_scale"] = float(meta["scale"])
            row[band + "_offset"] = (0.0 if props["earthsearch:boa_offset_applied"]
                                     else float(meta["offset"]))
        data.append(arr)
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", count=3, dtype="uint16", crs=projection, transform=transform,
                      width=128, height=128, compress="deflate", nodata=0) as dst:
            dst.write(np.stack(data).astype("uint16"))
            dst.descriptions = ("SCL", "B04", "B08")
            dst.update_tags(scene_id=row["scene_id"], acquired=row["acquired"])
        row["raster"] = client.save(mem.read(), ".tif")
    return row


def archived_chips(client):
    """Reuse a window only for the same CDSE product and target coordinates."""
    if client.refresh:
        return {}
    cache = {}
    runs = client.folder.parents[1] / "runs"
    for path in sorted(runs.glob("*/copernicus_metadata.csv")):
        try:
            for record in pd.read_csv(path).to_dict("records"):
                key = record["scene_id"], record["latitude"], record["longitude"]
                cache[key] = record
        except (KeyError, ValueError, OSError):
            client.note(path.parent.name, "Unreadable Sentinel cache index")
    return cache


def ingest(client, cfg, points):
    results = []
    cache = archived_chips(client)
    failures = 0
    targets = points[:cfg.sentinel_sites]
    for index, (lat, lon) in enumerate(targets, start=1):
        if index % 5 == 0:
            logging.info("Sentinel site %d of %d", index, len(targets))
        if failures >= 3:
            client.note("remaining sites", "Stopped after three catalogue failures", "error")
            break
        label = f"{lat},{lon}"
        with client.attempt(label):
            failures += 1
            start = cfg.start - timedelta(days=cfg.ndvi_days)
            # Prefer a pre-window scene so every fire in this run can use it.
            end = cfg.start - timedelta(days=1)
            result = client.fetch(API, {
                "collections": "sentinel-2-l2a", "limit": 100,
                "bbox": f"{lon-0.0001},{lat-0.0001},{lon+0.0001},{lat+0.0001}",
                "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
            }, ttl=86400)
            scenes = result["features"]
            require(isinstance(scenes, list), "Invalid STAC features")
            failures = 0
            candidates = [s for s in scenes if 0 <= s["properties"]["eo:cloud_cover"] <= cfg.cloud_percent]
            candidates.sort(key=lambda s: s["properties"]["datetime"], reverse=True)
            for scene in candidates[:8]:
                with client.attempt(scene["id"]):
                    row = cache.get((scene["id"], lat, lon))
                    if row:
                        name = row["raster"]
                        path = client.folder / name
                        if (re.fullmatch(r"[0-9a-f]{64}\.tif", name) and path.is_file()
                                and sha256(path.read_bytes()).hexdigest() == path.stem):
                            client.hits += 1
                            client.files.append(name)
                        else:
                            row = None
                    if not row:
                        row = chip(client, scene, (lat, lon))
                    if row:
                        results.append(row)
                        break
            else:
                client.note(label, "No usable Sentinel window")
    return pd.DataFrame(results)
