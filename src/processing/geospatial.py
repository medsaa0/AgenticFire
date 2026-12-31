"""Spatial sampling, coverage planning and WGS84 GeoParquet output."""
import json

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from pyproj import CRS
import shapely

from utils.config import BASE_POINTS


def haversine(lat1, lon1, lat2, lon2):
    a, b, x, y = map(np.radians, (lat1, lon1, lat2, lon2))
    h = np.sin((x - a) / 2)**2 + np.cos(a) * np.cos(x) * np.sin((y - b) / 2)**2
    return 12742.0176 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))


def sites(fires, radius, extra=()):
    """Pick actual detection locations covering the most remaining points first."""
    points = list(fires[["latitude", "longitude"]].itertuples(index=False, name=None))
    remaining = sorted(points + list(extra)) or BASE_POINTS.copy()
    selected = []
    while remaining:
        lat, lon = np.asarray(remaining).T
        coverage = haversine(lat[:, None], lon[:, None], lat, lon) <= radius
        i = coverage.sum(axis=1).argmax()
        selected.append(remaining[i])
        remaining = [p for p, covered in zip(remaining, coverage[i]) if not covered]
    return selected


def write_geo(frame, path):
    table = pa.Table.from_pandas(frame, preserve_index=False)
    geom = shapely.points(frame.longitude.to_numpy(float), frame.latitude.to_numpy(float))
    table = table.append_column("geometry", pa.array(shapely.to_wkb(geom), type=pa.binary()))
    geo = {"version": "1.0.0", "primary_column": "geometry", "columns": {"geometry": {
        "encoding": "WKB", "geometry_types": ["Point"], "crs": CRS("OGC:CRS84").to_json_dict()
    }}}
    meta = {**(table.schema.metadata or {}), b"geo": json.dumps(geo).encode()}
    pq.write_table(table.replace_schema_metadata(meta), path, compression="zstd")
