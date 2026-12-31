"""Left joins anchored on FIRMS. No future measurements or unbounded nearest matches."""
import pandas as pd

from processing.geospatial import haversine

FIELDS = {
    "open_meteo": "time latitude longitude requested_lat requested_lon elevation_m temperature_2m relative_humidity_2m wind_speed_10m wind_direction_10m precipitation rain apparent_temperature",
    "nasa_power": "time latitude longitude model_sources T2M RH2M WS10M PRECTOTCORR",
    "copernicus": "acquired latitude longitude scene_id cloud_percent ndvi scl resolution_m ndvi_file",
    "modis": "burn_date latitude longitude month product tile qa uncertainty_days resolution_m subset",
}


def attach(fires, data, source, cfg):
    cols = FIELDS[source].split() + [c for c in data if c.endswith("_unit") or c == "time_standard"]
    matches = []
    if source in ("open_meteo", "nasa_power"):
        hours = dict(tuple(data.groupby("time")))
        radius = cfg.open_km if source == "open_meteo" else cfg.power_km
    for fire in fires.itertuples(index=False):
        if source == "copernicus":
            subset = data.loc[(data.target_lat == fire.latitude) & (data.target_lon == fire.longitude)
                              & (data.acquired <= fire.fire_time)
                              & (data.acquired >= fire.fire_time - pd.Timedelta(days=cfg.ndvi_days))]
            radius, order = 0.008, ["acquired", "distance_km"]
        elif source == "modis":
            subset = data.loc[data.burn_date < fire.fire_time.floor("D")]
            radius, order = cfg.burn_km, ["burn_date", "distance_km"]
        else:
            subset = hours.get(fire.fire_time.floor("h"), data.iloc[:0])
            order = ["distance_km"]
        if not subset.empty:
            distance = haversine(fire.latitude, fire.longitude, subset.latitude, subset.longitude)
            subset = subset.assign(distance_km=distance).loc[distance <= radius]
        if subset.empty:
            matches.append({})
        else:
            chosen = subset.sort_values(order, ascending=[c == "distance_km" for c in order],
                                        kind="stable").iloc[0]
            matches.append(chosen.reindex(cols + ["distance_km"]).to_dict())
    output = pd.DataFrame(matches, columns=cols + ["distance_km"], index=fires.index)
    for col in cols:
        if col in ("time", "acquired", "month", "burn_date"):
            output[col] = pd.to_datetime(output[col], utc=True)
    return output.add_prefix(source + "_")


def integrate(tables, cfg):
    fires = tables["firms"].copy()
    fires["weather_hour"] = fires.fire_time.dt.floor("h")
    parts = [fires]
    counts = {}
    for source in FIELDS:
        joined = attach(fires, tables[source], source, cfg)
        counts[source] = int(joined[source + "_distance_km"].notna().sum())
        parts.append(joined)
    return pd.concat(parts[:3], axis=1), pd.concat(parts, axis=1), counts
