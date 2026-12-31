from dataclasses import replace
from datetime import date
import json
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from ingestion import copernicus, firms, modis, nasa_power, open_meteo
from main import run
from processing.geospatial import haversine, sites
from processing.integrate_data import integrate
from processing.rasters import FROM_MODIS, extract, ndvi
from processing.validation import REQUIRED, parse_firms_time, validate
from utils.api_helpers import Collector, DataError
from utils.config import Settings

CFG = Settings(date(2026, 12, 31))
FIRE = dict(zip(firms.FIELDS, "33.00511 -2.35226 304.82 0.39 0.36 2026-12-27 208 N20 VIIRS n 2.0NRT 269.99 1.56 N".split()),
            source="VIIRS_NOAA20_NRT")


def clean(source, rows):
    return validate(source, pd.DataFrame(rows), CFG)[0]


def open_reply():
    return dict(latitude=33.005272, longitude=-2.35, timezone="GMT", utc_offset_seconds=0,
                hourly_units=open_meteo.UNITS.copy(), hourly=dict(
                    time=["2026-12-27T02:00"], **{k: [v] for k, v in
                    zip(open_meteo.UNITS, [3.1, 56, 10.4, 360, 0, 0, None])}))


def power_reply():
    return dict(geometry=dict(coordinates=[-2.5, 33]), header=dict(time_standard="UTC", fill_value=-999),
                properties=dict(parameter={k: {"2026122702": v} for k, v in
                                          zip(nasa_power.UNITS, [9.58, 49.7, 6.1, -999])}),
                parameters={k: {"units": v} for k, v in nasa_power.UNITS.items()})


@pytest.fixture
def client(tmp_path):
    c = Collector(tmp_path, "test")
    c.fetch = Mock()
    return c


def test_firms(client, monkeypatch):
    monkeypatch.setenv("NASA_FIRMS_MAP_KEY", "test-only")
    payload = pd.DataFrame([FIRE])[firms.FIELDS].to_csv(index=False).encode()
    client.fetch.side_effect = [b"", payload, b"invalid"]
    d = firms.ingest(client, CFG)
    assert d.source.tolist() == ["VIIRS_NOAA20_NRT"]
    assert all("/-13,20,-1,36/5/2026-12-27" in a.args[0] for a in client.fetch.call_args_list)
    assert len(client.events) == 2


def test_open_batch(client):
    client.fetch.return_value = [open_reply(), open_reply()]
    result = open_meteo.ingest(client, CFG, [(33, -2.3), (33, -2.3), (33, -2.4)])
    assert len(result) == 2 and client.fetch.call_count == 1
    good, bad, report = validate("open_meteo", result, CFG)
    assert len(good) == 1 and bad.reason.tolist() == ["duplicate"]
    assert report["missing"]["apparent_temperature"] == 2
    result.loc[0, "wind_speed_10m_unit"] = "m/s"
    result.loc[1, "relative_humidity_2m"] = 101
    assert validate("open_meteo", result, CFG)[2]["invalid"] == 2


def test_power(client):
    client.fetch.return_value = power_reply()
    data = nasa_power.ingest(client, CFG, [(33, -2.51), (33, -2.5)])
    assert len(data) == 1 and client.fetch.call_args.args[1]["time-standard"] == "UTC"
    assert validate("nasa_power", data, CFG)[0].PRECTOTCORR.isna().all()
    data[list(nasa_power.UNITS)] = -999
    assert validate("nasa_power", data, CFG)[1].reason.iloc[0] == "all_measurements_missing"
    reply = power_reply()
    reply["header"]["time_standard"] = "LST"
    with pytest.raises(DataError):
        nasa_power.parse(reply, (33, -2.5))


def test_sentinel_cloud_filter(client, monkeypatch):
    client.fetch.return_value = {"features": [
        {"id": "cloud", "properties": {"eo:cloud_cover": 90, "datetime": "2026-12-24"}},
        {"id": "clear", "properties": {"eo:cloud_cover": 10, "datetime": "2026-12-20"}}]}
    chip = Mock(return_value={"raster": "test"})
    monkeypatch.setattr(copernicus, "chip", chip)
    assert len(copernicus.ingest(client, CFG, [(33, -2)])) == 1
    assert chip.call_args.args[1]["id"] == "clear"


def test_modis(client):
    client.files = ["subset.json"]
    layers = [dict(band=b, tile="h17v05", proc_date="2022251172554", calendar_date="2022-07-01",
                   modis_date="A2022182") for b in modis.BANDS]
    client.fetch.return_value = dict(latitude=35.1, longitude=-5.7, cellsize=463.312716528, subset=layers)
    data = modis.ingest(client, CFG, [(35.1, -5.7)])
    assert len(data) == 1 and data.month.iloc[0] == "2022-07-01"
    assert len(client.events) == 3


@pytest.mark.parametrize("module", [open_meteo, nasa_power, copernicus, modis])
def test_missing_response(module, client):
    client.fetch.return_value = {}
    assert module.ingest(client, CFG, [(33, -2)]).empty and client.events


def test_time_and_space():
    t = parse_firms_time(pd.Series(["2026-12-27"] * 4), pd.Series([5, 2359, 2400, 1260]))
    assert t[0] == pd.Timestamp("2026-12-27 00:05Z") and t[1].hour == 23 and t[2:].isna().all()
    assert haversine(0, 0, 0, 1) == pytest.approx(111.195, rel=1e-4)
    assert FROM_MODIS.transform(0, 0) == (0, 0)
    assert FROM_MODIS.transform(-518678.62, 3902714.6) == pytest.approx((-5.7, 35.1), abs=0.004)
    assert len(sites(clean("firms", [FIRE]), 0.5)) == 1


def test_validation():
    records = [FIRE, FIRE, {**FIRE, "latitude": "unknown"}, {**FIRE, "frp": "-2"},
               {**FIRE, "acq_time": 2500}, {**FIRE, "longitude": 0}]
    good, bad, q = validate("firms", pd.DataFrame(records), CFG)
    assert len(good) == 1 and q["duplicates"] == 1 and q["invalid"] == 4 and len(bad) == 5
    assert bad.iloc[1].latitude == "unknown"


def test_ndvi_mask():
    out = ndvi([0.2, 0, 0.2, -0.1], [0.6, 0, 0.6, 1], [4, 5, 8, 4])
    assert out[0] == pytest.approx(0.5) and np.isnan(out[1:]).all()


def test_integrate():
    tables = {k: clean(k, []) for k in REQUIRED}
    assert integrate(tables, CFG)[1].empty
    tables["firms"] = clean("firms", [FIRE, {**FIRE, "latitude": "28"}, {**FIRE, "acq_time": "315"}])
    tables["open_meteo"] = validate("open_meteo", open_meteo.parse(open_reply(), (33, -2.35)), CFG)[0]
    tables["nasa_power"] = validate("nasa_power", nasa_power.parse(power_reply(), (33, -2.5)), CFG)[0]
    point = dict(latitude=33.00511, longitude=-2.35226)
    veg = dict(**point, target_lat=33.00511, target_lon=-2.35226, scl=4, resolution_m=10,
               ndvi=0.5, cloud_percent=5, scene_id="scene", raster="test", ndvi_file="test")
    tables["copernicus"] = clean("copernicus", [dict(veg, acquired=t) for t in
        ("2026-12-27T04:00:00Z", "2026-12-24T00:00:00Z", "2026-10-01T00:00:00Z")])
    history = dict(**point, product="MCD64A1.061", qa=3, resolution_m=463.3127, uncertainty_days=1,
                   tile="h17v05", subset="test", proc_date="2022251172554")
    tables["modis"] = clean("modis", [
        dict(history, month="2022-07-01", burn_date="2022-07-14", day_of_year=195),
        dict(history, month="2026-12-01", burn_date="2026-12-27", day_of_year=361)])
    weather, full, counts = integrate(tables, CFG)
    assert len(weather) == len(full) == 3
    assert counts == {"open_meteo": 1, "nasa_power": 1, "copernicus": 2, "modis": 2}
    assert full.copernicus_acquired[0].day == 24 and full.modis_burn_date[0].year == 2022
    assert full.nasa_power_T2M[0] != full.open_meteo_temperature_2m[0]
    assert pd.isna(full.copernicus_ndvi[1]) and pd.isna(full.nasa_power_T2M[2])


def test_retry(client, monkeypatch):
    monkeypatch.setattr("utils.api_helpers.time.sleep", Mock())
    client.session.get = Mock(side_effect=[Mock(status_code=429, headers={"Retry-After": "1"}),
                                           Mock(status_code=200)])
    assert client.request("https://example.invalid").status_code == 200 and client.requests == 2


def test_pipeline_isolation_and_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(firms, "ingest", Mock(return_value=pd.DataFrame([FIRE])))
    for module in (open_meteo, nasa_power, copernicus, modis):
        monkeypatch.setattr(module, "ingest", Mock(side_effect=RuntimeError("SECRET")))
    first = run(CFG, tmp_path)
    assert first["status"] == "partial" and first["detections"] == 1 and "SECRET" not in json.dumps(first, default=str)
    second = run(CFG, tmp_path, replay=first["run"])
    assert firms.ingest.call_count == 1
    assert second["matches"] == first["matches"]
    for report in [first, second]:
        path = tmp_path / "processed" / report["run"] / "wildfire_environmental_dataset.parquet"
        assert len(pd.read_parquet(path)) == 1


def test_cutoff_and_bad_measurement():
    cfg = replace(CFG, as_of="2026-12-27T01:57:00Z")
    frame = open_meteo.parse(open_reply(), (33.0, -2.35))
    assert validate("open_meteo", frame, cfg)[1].reason.tolist() == ["future_timestamp"]
    frame["temperature_2m"] = "abc"
    assert validate("open_meteo", frame, CFG)[1].reason.tolist() == ["temperature_2m"]


def test_modis_pixel_centers_overlap_and_qa(client, tmp_path):
    data = dict(nrows=2, ncols=2, cellsize=463.312716528, xllcorner="-520763.53",
                yllcorner="3900629.80", subset=[
                    dict(calendar_date="2022-07-01", band=k, data=v)
                    for k, v in zip(modis.BANDS, [[195, -2, 196, 0], [2, 0, 2, 0], [3, 0, 1, 3]])])
    meta = dict(month="2022-07-01", product="MCD64A1.061", tile="h17v05",
                proc_date="2022251172554", resolution_m=data["cellsize"])
    records = []
    for x in ["-520763.53", "-520763.54"]:
        name = client.save(json.dumps(dict(data, xllcorner=x)).encode(), ".json")
        records.append(dict(meta, subset=name))
    rows, stats = extract("modis", pd.DataFrame(records), pd.DataFrame(), client, tmp_path)
    assert stats["water_or_unmapped_pixels"] == 2 and stats["unburned_pixels"] == 2
    assert rows.latitude.iloc[0] > rows.latitude.iloc[1]
    cleaned, bad, report = validate("modis", rows, CFG)
    assert cleaned.burn_date.iloc[0] == pd.Timestamp("2022-07-14", tz="UTC")
    assert report["duplicates"] == 1 and len(bad) == 3 and report["invalid"] == 2


def test_archive_integrity(tmp_path):
    client = Collector(tmp_path, "test")
    response = Mock(content=b'{"features":[]}')
    response.json.return_value = {"features": []}
    client.request = Mock(return_value=response)
    for _ in range(2):
        client.fetch("https://example.invalid", ttl=3600)
    assert client.request.call_count == 1 and client.hits == 1
    (client.folder / client.files[0]).write_text("damaged")
    with pytest.raises(DataError, match="Damaged archive"):
        client.fetch("https://example.invalid", ttl=3600)


def test_empty_run_and_no_publication(tmp_path, monkeypatch):
    for module in [firms, open_meteo, nasa_power, copernicus, modis]:
        monkeypatch.setattr(module, "ingest", Mock(return_value=pd.DataFrame()))
    report = run(CFG, tmp_path)
    assert report["detections"] == 0
    assert not (tmp_path / "reports/latest.json").exists()
    assert pd.read_parquet(tmp_path / "processed" / report["run"] / "wildfire_environmental_dataset.parquet").empty
