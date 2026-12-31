"""Collect, validate and integrate a versioned Phase 1 snapshot."""
import argparse
from dataclasses import asdict
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import logging
from pathlib import Path
from uuid import uuid4

import pandas as pd
import truststore

from ingestion import copernicus, firms, modis, nasa_power, open_meteo
from processing import rasters
from processing.geospatial import sites, write_geo
from processing.integrate_data import integrate
from processing.validation import validate
from utils.api_helpers import Collector, DataError
from utils.config import ROOT, Settings

SOURCES = {
    "firms": (firms, "firms_morocco_combined"),
    "open_meteo": (open_meteo, "open_meteo_weather"),
    "nasa_power": (nasa_power, "nasa_power_weather"),
    "copernicus": (copernicus, "copernicus_metadata"),
    "modis": (modis, "modis_burned_area_metadata"),
}


def dump(path, obj):
    path.write_text(json.dumps(obj, default=str, indent=2), encoding="utf-8")


def locations(source, fires, cfg):
    if source == "open_meteo":
        return sites(fires, min(5, cfg.open_km / 2))
    if source == "nasa_power":
        return list(fires[["latitude", "longitude"]].itertuples(index=False, name=None)) or sites(fires, 1)
    if source == "copernicus":
        return sites(fires, 0.5)
    # Prioritize the northern forest belt, then move south.
    centers = sites(fires, 15, [(35.1, -5.7), (34.03, -6.84), (31.63, -8.0), (26.75, -11.67)])
    return sorted(centers, reverse=True)


def collect(source, client, cfg, tables, raw, report):
    module, filename = SOURCES[source]
    frame = pd.DataFrame()
    with client.attempt("ingest"):
        if source == "firms":
            frame = module.ingest(client, cfg)
        else:
            points = locations(source, tables["firms"], cfg)
            report["candidate_sites"] = len(nasa_power.cells(points)) if source == "nasa_power" else len(points)
            if source == "copernicus":
                report["site_limit"] = cfg.sentinel_sites
            frame = module.ingest(client, cfg, points)
    report["api_rows"] = len(frame)
    if source == "firms" and frame.empty and any(e["level"] == "error" for e in client.events):
        existing = raw.parents[1] / (filename + ".csv")
        if existing.is_file():
            with client.attempt("legacy fallback"):
                frame = pd.read_csv(existing, dtype=str)
                report["legacy_rows"] = len(frame)
    snapshot = raw / (filename + ".csv")
    frame.to_csv(snapshot, index=False)
    report["snapshot_sha256"] = sha256(snapshot.read_bytes()).hexdigest()


def read_snapshot(source, raw, checksum=None):
    filename = raw / (SOURCES[source][1] + ".csv")
    try:
        if checksum and sha256(filename.read_bytes()).hexdigest() != checksum:
            raise DataError("Snapshot checksum mismatch")
        return pd.read_csv(filename, dtype=str if source == "firms" else {"time": str, "proc_date": str})
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def run(cfg, root=ROOT / "data", *, replay=None, refresh=False):
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex[:8]
    stage, processed, quarantine, reports = [root / k / run_id for k in
                                              ("staging", "processed", "quarantine", "reports")]
    raw = root / "raw" / "runs" / (replay or run_id)
    if replay:
        manifest = json.loads((raw / "manifest.json").read_text(encoding="utf-8"))
        opts = manifest["settings"]
        cfg = Settings(**{**opts, "day": date.fromisoformat(opts["day"])})
    else:
        raw.mkdir(parents=True)
    for path in (stage, processed, quarantine, reports):
        path.mkdir(parents=True)
    result = dict(run=run_id, raw_run=replay or run_id, settings=asdict(cfg), sources={})
    tables = {}
    logging.info("Run %s | %s through %s UTC", run_id, cfg.start, cfg.day)
    for source in SOURCES:
        logging.info("Processing %s", source)
        client = Collector(root, source, refresh)
        report = result["sources"][source] = {}
        if not replay:
            collect(source, client, cfg, tables, raw, report)
        else:
            report["replayed"] = True
            report["original_events"] = manifest["sources"][source]["events"]
        frame = pd.DataFrame()
        with client.attempt("read snapshot"):
            checksum = manifest["sources"][source].get("snapshot_sha256") if replay else None
            frame = read_snapshot(source, raw, checksum)
        raster = source in ("copernicus", "modis")
        if raster:
            report["metadata_rows"] = len(frame)
            metadata, frame = frame, pd.DataFrame()
            with client.attempt("raster processing"):
                frame, report["pixels"] = rasters.extract(source, metadata, tables["firms"], client, stage)
        try:
            clean, bad, quality = validate(source, frame, cfg)
        except Exception as exc:
            client.note("validation", type(exc).__name__, "error")
            clean, _, quality = validate(source, pd.DataFrame(), cfg)
            bad = frame.assign(reason="schema_failure")
            quality.update(rows=len(frame), invalid=len(frame))
        report.update(quality)
        report.update(client.report())
        client.session.close()
        if not bad.empty:
            bad.to_parquet(quarantine / (source + ".parquet"), index=False)
        if client.events:
            dump(quarantine / (source + "_events.json"), client.events)
        tables[source] = clean
        suffix = "_processed" if raster else "_cleaned"
        write_geo(clean, stage / (source + suffix + ".parquet"))
        logging.info("%s | %d valid, %d invalid, %d duplicates | %d requests, %d cache hits",
                     source, quality["valid"], quality["invalid"], quality["duplicates"],
                     client.requests, client.hits)
    if not replay:
        dump(raw / "manifest.json", result)
    weather, combined, result["matches"] = integrate(tables, cfg)
    result["detections"] = len(combined)
    for name, frame in [("firms_weather_integrated", weather), ("wildfire_environmental_dataset", combined)]:
        write_geo(frame, processed / (name + ".parquet"))
    result["status"] = "partial" if any(
        e["level"] == "error" for r in result["sources"].values()
        for e in r["events"] + r.get("original_events", [])
    ) else "ok"
    dump(reports / "quality.json", result)
    if not replay and len(combined) and result["status"] == "ok":
        pointer = root / "reports" / (run_id + ".tmp")
        dump(pointer, {"run": run_id})
        pointer.replace(root / "reports" / "latest.json")
    logging.info("%s | %d detections | matches %s", result["status"], len(combined), result["matches"])
    logging.info("Outputs %s | report %s", processed, reports / "quality.json")
    return result


def main():
    args = argparse.ArgumentParser(description=__doc__)
    mode = args.add_mutually_exclusive_group()
    mode.add_argument("--replay", help="Reprocess a recorded raw run ID without network access")
    mode.add_argument("--refresh", action="store_true", help="Bypass response caches")
    options = args.parse_args()
    if options.replay and Path(options.replay).name != options.replay:
        args.error("Expected a run ID")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    truststore.inject_into_ssl()
    run(Settings.load(), replay=options.replay, refresh=options.refresh)


if __name__ == "__main__":
    main()
