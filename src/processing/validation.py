"""Declarative record checks with all reasons retained against the unmodified input."""
import pandas as pd

from ingestion import firms, nasa_power, open_meteo
from utils.config import BBOX

UNITS = {"open_meteo": open_meteo.UNITS, "nasa_power": nasa_power.UNITS}
RANGES = {
    "firms": {"bright_ti4": (100, 600), "bright_ti5": (100, 600), "frp": (0, 1e6),
              "scan": (0.01, 10), "track": (0.01, 10)},
    "open_meteo": {"temperature_2m": (-90, 65), "relative_humidity_2m": (0, 100),
                   "wind_speed_10m": (0, 500), "wind_direction_10m": (0, 360),
                   "rain": (0, 1000), "precipitation": (0, 1000), "apparent_temperature": (-120, 95)},
    "nasa_power": {"T2M": (-90, 65), "RH2M": (0, 100), "WS10M": (0, 140), "PRECTOTCORR": (0, 1000)},
    "copernicus": {"ndvi": (-1, 1), "cloud_percent": (0, 100), "resolution_m": (10, 10),
                   "scl": (4, 5), "target_lat": (20, 36), "target_lon": (-13, -1)},
    "modis": {"day_of_year": (1, 366), "qa": (0, 255), "uncertainty_days": (0, 100),
              "resolution_m": (463.3, 463.4)},
}
REQUIRED = {
    "firms": [*firms.FIELDS, "source"],
    "open_meteo": ["time", "time_standard", "requested_lat", "requested_lon"],
    "nasa_power": ["time", "time_standard", "fill_value"],
    "copernicus": ["acquired", "scene_id", "raster", "ndvi_file"],
    "modis": ["burn_date", "month", "product", "tile", "proc_date", "subset"],
}


def parse_firms_time(date, hhmm):
    digits = hhmm.astype("string").str.replace(r"\.0$", "", regex=True).str.zfill(4)
    valid = digits.str.fullmatch(r"(?:[01]\d|2[0-3])[0-5]\d")
    text = date.astype("string") + " " + digits.where(valid)
    return pd.to_datetime(text, format="%Y-%m-%d %H%M", errors="coerce", utc=True)


def validate(source, frame, cfg):
    raw = frame.reset_index(drop=True)
    d = raw.copy()
    unit_cols = [field + "_unit" for field in UNITS.get(source, {})]
    for col in [*REQUIRED[source], *RANGES[source], *unit_cols, "latitude", "longitude"]:
        if col not in d:
            d[col] = pd.NA
    errors = pd.Series("", index=d.index, dtype="string")

    def check(valid, label):
        bad = ~valid.fillna(False)
        errors.loc[bad] += label + "|"

    def numeric(field, bounds, optional=False):
        values = pd.to_numeric(d[field], errors="coerce").astype("float64")
        missing = d[field].isna()
        if source == "nasa_power" and field in UNITS[source]:
            fill = values.eq(d.fill_value) | values.eq(-999)
            missing |= fill
            values = values.mask(fill)
        check(values.between(*bounds) | (optional & missing), field)
        d[field] = values

    west, south, east, north = BBOX
    numeric("latitude", (south, north))
    numeric("longitude", (west, east))
    for field in REQUIRED[source]:
        check(d[field].notna() & d[field].astype("string").str.strip().ne(""), "missing_" + field)
    if source == "nasa_power":
        numeric("fill_value", (-1e10, -100))
    for field, bounds in RANGES[source].items():
        numeric(field, bounds, optional=source in UNITS)

    if source == "firms":
        d["fire_time"] = parse_firms_time(d.acq_date, d.acq_time)
        d["acq_time"] = d.fire_time.dt.strftime("%H%M")
        d["source"] = d.source.astype("string").str.upper().str.removeprefix("FIRMS_")
        check(d.fire_time.notna(), "invalid_acquisition")
        check(d.satellite.eq(d.source.map(firms.SOURCES)), "satellite_source")
        check(d.instrument.eq("VIIRS"), "instrument")
        check(d.daynight.isin(["D", "N"]), "daynight")
        check(d.confidence.isin(["l", "n", "h"]), "confidence")
        timestamp = "fire_time"
    elif source in UNITS:
        if source == "nasa_power":
            text = d.time.astype("string")
            d["time"] = pd.to_datetime(text.where(text.str.fullmatch(r"\d{10}")),
                                       format="%Y%m%d%H", utc=True, errors="coerce")
        else:
            numeric("requested_lat", (south, north))
            numeric("requested_lon", (west, east))
            text = d.time.astype("string")
            d["time"] = pd.to_datetime(text.where(text.str.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:00")),
                                       format="%Y-%m-%dT%H:%M", errors="coerce", utc=True)
        check(d.time_standard.eq("UTC") & d.time.notna(), "invalid_utc_hour")
        for field, unit in UNITS[source].items():
            check(d[field + "_unit"].eq(unit), "unit_" + field)
        check(d[list(UNITS[source])].notna().any(axis=1), "all_measurements_missing")
        timestamp = "time"
    elif source == "copernicus":
        text = d.acquired.astype("string")
        d["acquired"] = pd.to_datetime(text, utc=True, format="ISO8601", errors="coerce")
        check(d.acquired.notna() & text.str.endswith(("Z", "+00:00")), "invalid_acquisition")
        check(d.cloud_percent.le(cfg.cloud_percent) & d.scl.isin([4, 5]), "cloud_or_class")
        timestamp = "acquired"
    else:
        for field in ["burn_date", "month"]:
            d[field] = pd.to_datetime(d[field], format="ISO8601", utc=True, errors="coerce")
        check(d.burn_date.dt.day_of_year.eq(d.day_of_year) & d.month.dt.day.eq(1)
              & d.month.dt.strftime("%Y-%m").eq(d.burn_date.dt.strftime("%Y-%m")), "invalid_burn_date")
        check(d["product"].eq("MCD64A1.061"), "product")
        check(d.qa.mod(1).eq(0) & d.qa.mod(4).eq(3), "qa_water_or_invalid")
        timestamp = "burn_date"

    limit = pd.Timestamp(cfg.day, tz="UTC") + pd.Timedelta(days=1)
    check(d[timestamp].isna() | (d[timestamp] < limit), "outside_end_date")
    if cfg.as_of:
        check(d[timestamp].isna() | (d[timestamp] <= pd.Timestamp(cfg.as_of)), "future_timestamp")
    if source == "firms":
        check(d.fire_time >= pd.Timestamp(cfg.start, tz="UTC"), "outside_start_date")

    subset = None
    if source == "modis":
        subset = ["latitude", "longitude", "burn_date"]
    elif source == "copernicus":
        subset = ["scene_id", "acquired", "target_lat", "target_lon"]
    elif source == "open_meteo":
        subset = [c for c in d if c not in ("requested_lat", "requested_lon")]
    valid = errors.eq("")
    dup = d.loc[valid].duplicated(subset=subset)
    errors.loc[dup[dup].index] = "duplicate|"
    good = d.loc[errors.eq("")].reset_index(drop=True)
    bad = raw.loc[errors.ne("")].copy()
    bad["reason"] = errors.loc[bad.index].str.rstrip("|")
    report = dict(rows=len(d), valid=len(good), invalid=int((~valid).sum()), duplicates=int(dup.sum()),
                  missing={k: int(v) for k, v in d.isna().sum().items() if v},
                  reasons=bad.reason.value_counts().to_dict())
    return good, bad, report
