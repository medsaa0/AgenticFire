"""Opt-in end-to-end HTTPS checks. Run explicitly with pytest tests/live.py."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import pytest
import rasterio
import truststore

from ingestion import copernicus, firms, modis, nasa_power, open_meteo
from processing.rasters import extract
from processing.validation import validate
from utils.api_helpers import Collector
from utils.config import Settings


@pytest.fixture(scope="module")
def cfg():
    truststore.inject_into_ssl()
    return Settings.load()


@pytest.fixture
def workspace():
    with TemporaryDirectory(prefix="agenticfire-live-") as folder:
        yield Path(folder)


@pytest.mark.parametrize("module", [firms, open_meteo, nasa_power, copernicus, modis])
def test_real_provider(module, cfg, workspace):
    source = module.__name__.split(".")[-1]
    client = Collector(workspace, source, refresh=True)
    # A known fire-season composite with mapped burns in the northern forest belt.
    if source == "modis":
        cfg = replace(cfg, burn_months=("2022-07",))
    targets = [(35.1, -5.7)] if source == "modis" else [(33.00511, -2.35226)]
    args = () if source == "firms" else (targets,)
    data = module.ingest(client, cfg, *args)
    assert client.requests and client.files and not client.hits
    if source == "firms":
        assert len(client.files) == 3
    if source in ("copernicus", "modis"):
        assert not data.empty, client.events
        fires = pd.DataFrame(targets, columns=["latitude", "longitude"])
        data, stats = extract(source, data, fires, client, workspace)
        if source == "copernicus":
            assert stats["usable_pixels"] > 0
            with rasterio.open(workspace / data.ndvi_file.iloc[0]) as image:
                assert image.res == (10, 10) and image.crs and image.count == 1
    assert not [e for e in client.events if e["level"] == "error"]
    good, bad, report = validate(source, data, cfg)
    if source != "firms" or not data.empty:
        assert not good.empty, report
    assert len(data) == len(good) + len(bad)
