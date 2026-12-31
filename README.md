# AgenticFire

Phase 1 collects and integrates real wildfire and environmental observations for Morocco. It produces a point dataset with one row per valid VIIRS detection, an independent record of historical burned pixels, and georeferenced vegetation rasters. The study rectangle is WGS84 with west −13°, south 20°, east −1°, north 36°. It includes parts of neighbouring countries and the ocean. There is no administrative boundary filter.

## Run locally

The project was tested on Windows with Python 3.14 and the pinned dependencies in [requirements.txt](requirements.txt). From the repository root, create the virtual environment if needed. Keep an existing `.env` in place.

```powershell
if (!(Test-Path .venv)) { py -3.14 -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Request a free [NASA FIRMS MAP_KEY](https://firms.modaps.eosdis.nasa.gov/api/map_key/) and set `NASA_FIRMS_MAP_KEY` in `.env` or the process environment. Environment variables take precedence. Keep credentials out of Git, logs and issue reports. If a key has appeared in a tracked file, rotate it before sharing the repository.

```powershell
.\.venv\Scripts\python.exe src/main.py
```

With the environment activated the same command is `python src/main.py`. The first run can take several minutes. It requests POWER cells sequentially, downloads selected Sentinel-2 windows, and requests four monthly MODIS layers per site by default. A summary prints the run ID, source counts, matches, errors and output paths. The pipeline uses the operating system trust store for HTTPS.

To find the latest successful nonempty live dataset in PowerShell, run

```powershell
$run = (Get-Content data/reports/latest.json -Raw | ConvertFrom-Json).run
Get-Content "data/reports/$run/quality.json" -Raw
.\.venv\Scripts\python.exe -c "import pandas as pd; d=pd.read_parquet('data/processed/$run/wildfire_environmental_dataset.parquet'); print(d.head())"
```

## Data sources and authentication

| Source and access | Main fields | Time resolution | Spatial resolution |
| --- | --- | --- | --- |
| [NASA FIRMS area API](https://firms.modaps.eosdis.nasa.gov/api/area/) with MAP_KEY | Original VIIRS fields including `latitude`, `longitude`, `acq_date`, `acq_time`, `satellite`, `instrument`, `confidence`, `frp` (MW), `daynight`, `bright_ti4`, `bright_ti5` (K), `scan`, `track`, `version`, plus feed `source` and UTC `fire_time` | Overpass, minute timestamp | VIIRS nominal 375 m |
| [Open-Meteo Historical Weather](https://open-meteo.com/en/docs/historical-weather-api), public archive | UTC `time`, requested and returned coordinates, elevation, `temperature_2m` and `apparent_temperature` (°C), `relative_humidity_2m` (%), `wind_speed_10m` (km/h), `wind_direction_10m` (degrees), `precipitation` and `rain` (mm) | Hourly model and reanalysis values | Model-dependent grid, roughly 9–25 km. Returned grid coordinates drive matching |
| [NASA POWER hourly point API](https://power.larc.nasa.gov/docs/services/api/temporal/hourly/), public | UTC `time`, query coordinates, `model_sources`, `T2M` (°C), `RH2M` (%), `WS10M` (m/s), `PRECTOTCORR` (mm/hour) | Hourly aggregates requested explicitly in UTC | Native model grid. Query points grouped at 0.5° latitude × 0.625° longitude |
| [Copernicus Data Space STAC](https://stac.dataspace.copernicus.eu/v1/) and [public Sentinel-2 L2A COGs](https://registry.opendata.aws/sentinel-2-l2a-cogs/) | Product ID, catalogue and tile acquisition times, cloud percentage, B04, B08, scene class, sample coordinates, NDVI and raster reference | Irregular clear-sky acquisitions | 10 m reflectance, 20 m scene classification (SCL) |
| [NASA MCD64A1.061](https://doi.org/10.5067/MODIS/MCD64A1.061) via [ORNL DAAC TESViS](https://modis.ornl.gov/data/modis_webservice.html) | Composite month, tile, processing code, `day_of_year`, estimated `burn_date`, uncertainty in days, QA, pixel centre, source subset | Monthly product with estimated ordinal burn day | Nominal 500 m, native sinusoidal spacing about 463.313 m |

The public Copernicus catalogue identifies scenes. Each mirrored GeoTIFF must match the exact CDSE product URI. This route requires no Copernicus client secret. The separate [Sentinel Hub Process API](https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/Overview.html) uses OAuth client credentials and is outside this workflow. ORNL provides [Collection 6.1 subsets](https://modis.ornl.gov/cgi-bin/sites/site/?network=FORESTGEO&network_siteid=Harvard-Forest&product=MCD64A1) without Earthdata login. Native granules can also be found through [NASA Earthdata](https://search.earthdata.nasa.gov/). Follow each provider's licensing, attribution and usage limits. Credit modified Copernicus Sentinel data, NASA FIRMS, POWER, Open-Meteo, and the [ORNL DAAC web service](https://doi.org/10.3334/ORNLDAAC/1600) with the MCD64A1 product when distributing derived outputs.

## Configuration

Set optional overrides in [`.env.example`](.env.example) by copying the desired settings into your private `.env`. The run manifest records resolved parameters and the UTC cutoff. Credentials are excluded.

| Variable | Default | Meaning |
| --- | --- | --- |
| `AF_DATE` | Today UTC | Inclusive end date in YYYY-MM-DD format. FIRMS NRT history depends on feed availability |
| `AF_DAYS` | 5 | FIRMS window of 1–10 days |
| `AF_OPEN_KM` | 15 | Maximum distance to the returned Open-Meteo point |
| `AF_POWER_KM` | 40 | Maximum distance to the coarser POWER query point |
| `AF_NDVI_DAYS` | 30 | Maximum age of NDVI at the time of detection |
| `AF_CLOUD_PERCENT` | 50 | Maximum scene cloud percentage, in addition to the pixel mask |
| `AF_SENTINEL_SITES` | 64 | Maximum number of prioritized 1.28 km square windows |
| `AF_BURN_MONTHS` | 2022-06,2022-07,2022-08,2022-09 | Historical fire-season sample. Supply a comma-separated list of YYYY-MM values for a different archive period |
| `AF_BURN_KM` | 5 | Maximum distance to a historical burned pixel centre |

## Architecture and outputs

`src/main.py` loads settings, runs collectors in `src/ingestion`, validates the FIRMS anchors, selects coverage points, processes the other feeds and performs the joins. The utilities in `src/utils` handle settings, retry limits, caching and immutable source storage. `src/processing` handles validation, geographic selection, raster conversion and integration. Legacy profile and diagnostic scripts refer to the original CSVs and are independent of this workflow.

All outputs are local and ignored by Git. Each run has a new UTC ID with a random suffix. The ten pre-existing files directly under `data/raw` and `data/processed` stay unchanged. The original Open-Meteo CSV lacks coordinates and three requested variables. The original POWER code omitted `time-standard=UTC` despite writing UTC labels. The new pipeline uses independently acquired weather. If FIRMS fails entirely, it can read the existing combined FIRMS CSV, flag the fallback and retain only records inside the requested time window.

| Location | Contents |
| --- | --- |
| `data/raw/objects/<source>/` | SHA-256 named original CSV/JSON responses and Sentinel-2 three-band GeoTIFF windows. Disposable `.ref` cache pointers are separate |
| `data/raw/runs/<id>/` | Run manifest, `firms_morocco_combined.csv`, `open_meteo_weather.csv`, `nasa_power_weather.csv`, `copernicus_metadata.csv`, `modis_burned_area_metadata.csv`. Raster metadata points to source objects |
| `data/staging/<id>/` | `firms_cleaned.parquet`, `open_meteo_cleaned.parquet`, `nasa_power_cleaned.parquet`, `copernicus_processed.parquet`, `modis_processed.parquet`, and one `ndvi_<hash>.tif` per usable window |
| `data/processed/<id>/` | `firms_weather_integrated.parquet` and `wildfire_environmental_dataset.parquet` |
| `data/quarantine/<id>/` | Rejected records with reasons, including duplicates. JSON event files record empty responses, failed requests, unavailable scenes and processing errors |
| `data/reports/<id>/quality.json` | Inputs, checksums, source statistics, missing field counts, reasons, mask counts, matches, HTTP counts, cache hits and execution status |
| `data/reports/latest.json` | Pointer updated only after a nonempty live run without recorded source errors |

Staged and integrated tables are GeoParquet with WKB point geometry in longitude/latitude order (OGC CRS84). The integrated geometry represents the fire. Source columns use `open_meteo_`, `nasa_power_`, `copernicus_` and `modis_` prefixes, including coordinates, times and `distance_km`. Weather measurements retain individual `_unit` fields. NDVI GeoTIFFs retain their projected CRS, acquisition metadata, 10 m pixel grid and floating-point NaN mask. The original MODIS grids remain in the native ORNL JSON responses.

## Quality and matching

1. FIRMS requests VIIRS SNPP, NOAA-20 and NOAA-21 independently. A header-only file means zero detections. UTC acquisition times are parsed from zero-padded HHMM. Invalid dates, coordinates outside the rectangle, unknown satellite/feed pairs, invalid class codes and implausible numeric values are quarantined. Exact repeated detections are removed after normalization.
2. [Validation schemas](src/processing/validation.py) check required columns, numeric ranges, unit strings, UTC, missing values, duplicate keys and source-specific QA. POWER fill codes become null. Entirely missing weather hours, malformed values and timestamps after the captured run start are rejected. A partially measured hour remains usable with nulls. Counts obey `rows = valid + invalid + duplicates`. Quarantine includes the last two groups. Errors in whole API responses are counted as events separately.
3. Open-Meteo batches up to 25 locations per request, starting one day before the FIRMS window. POWER uses a four-day lead for publication delay. Each feed is independently filtered to the UTC hour containing the detection and joined to its nearest eligible point by haversine distance. POWER grid grouping approximates the source resolution. A returned point does not imply a station at that location. Neither weather product is a direct station measurement.
4. Site selection prioritizes actual detections covering the most nearby points. For Sentinel-2, a 500 m grouping radius reduces duplicate imagery. Search covers the days preceding the FIRMS window and tries up to eight recent candidates from the first 100 STAC results per target. The COG scale and any unapplied radiometric offset are applied once. SCL is expanded by nearest neighbour. Only vegetation (4) and non-vegetated land (5) with valid reflectances and a positive denominator are retained. NDVI equals `(B08 - B04) / (B08 + B04)`. Each sample belongs to the exact target coordinate, and its pixel centre must be within 8 m. Only the most recent prior acquisition within the age limit is used. SCL describes land conditions at acquisition time.
5. MODIS requests subsets with nominal 25 km half-width around grouped detections and reference points. The [MCD64A1 user guide](https://lpdaac.usgs.gov/documents/1006/MCD64_User_Guide_V61.pdf) defines unburned land (0), unmapped cells (−1), water (−2) and QA bits. These non-burn categories are counted separately. Pixel centres are reconstructed from the lower-left corner, north-first rows and the MODIS sinusoidal grid, then transformed to longitude and latitude. Burn candidates require land and valid data bits, an ordinal day in the composite month and valid uncertainty. Overlapping subsets are deduplicated by pixel and burn date. Matching selects the latest burn strictly before the detection day, then the closest centre within the radius. All historic samples remain in staging.

The two left joins retain every valid detection even when all context is absent. A missing match can mean insufficient coverage, cloud, product latency or no qualifying observation. The output cannot establish that a thermal anomaly was a wildfire or that an unmatched site has never burned. Historical coverage is limited to requested months and areas. The rectangle and sampling design do not constitute a nationwide inventory. POWER and Open-Meteo may incorporate later model revisions. This dataset does not guarantee point-in-time availability for prediction.

## Reproducibility and troubleshooting

Use a saved raw run ID to reproduce its inputs, cutoff and settings offline. Replay creates new outputs and leaves the live pointer intact. After setting `$run` as above, use

```powershell
.\.venv\Scripts\python.exe src/main.py --replay $run
.\.venv\Scripts\python.exe tests/verify_run.py $run
```

For an exact comparison append `--replay <new-replay-id>` to the verifier command. It checks hashes, geometries, masks, NDVI arithmetic, counts and constraints and compares all seven tables. Keep both the raw manifest directory and its referenced objects.

Requests use bounded retries on transient failures and respect numeric Retry-After delays. The service may require a later retry. Response caches last one hour for Open-Meteo, six hours for POWER, a day for CDSE searches and 90 days for satellite product metadata and ORNL subsets. Product-matched, checksum-verified image windows can be reused. FIRMS is queried each live run. Use `python src/main.py --refresh` inside the environment to bypass caches. POWER, Sentinel catalogue and MODIS collectors stop after repeated consecutive failures. A partial run still writes available outputs. Check the report and event files, correct the credentials or connection, then rerun. For missing imagery, broaden the lookback or site cap. For missing burn coverage, select other available months. Missing observations are never imputed.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest tests/live.py -q -p no:cacheprovider
```

The first command uses offline fixtures and mocked responses confined to tests. The second explicitly contacts all five providers with caches disabled in a temporary directory. It requires network access, a working FIRMS key and available imagery. It exercises a Moroccan Sentinel target and a July 2022 northern Morocco MODIS subset. Real-time feed availability can vary.

## Verified local snapshot

The 31 December 2026 run `20261231T023226Z-162d5708` used the 27–31 December UTC search window, including archived provider responses downloaded during the same session. It retained 42 NOAA-20 and 60 NOAA-21 detections. SNPP returned a header-only response. The analytical table contains 102 rows and 75 columns. This snapshot is local and excluded from Git.

| Input | Candidate records | Valid unique | Invalid | Duplicates | Detections with a match |
| --- | ---: | ---: | ---: | ---: | ---: |
| FIRMS | 102 | 102 | 0 | 0 | 102 anchors |
| Open-Meteo | 5,904 | 5,043 | 861 | 0 | 102 |
| POWER | 5,616 | 4,368 | 1,248 | 0 | 87 |
| Sentinel-2 samples | 120 | 100 | 1 | 19 | 100 |
| MCD64A1 burn candidates | 2,044 | 1,151 | 0 | 893 | 1 |

Open-Meteo returned 861 hours beyond the run cutoff. All 1,248 rejected POWER records lacked every requested measurement. The Sentinel search yielded 52 windows across 53 targets and one sampled pixel failed the land mask. The 160 MODIS site-months cover June–September 2022. One historical burn lay within 5 km of a detection, which establishes proximity only. Replaying the saved inputs as `20261231T023252Z-82dd4229` reproduced all seven tables with zero network requests.
