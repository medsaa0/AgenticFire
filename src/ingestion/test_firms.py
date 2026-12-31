"""Backward-compatible standalone FIRMS check. Use src/main.py for a full run."""
if __name__ == "__main__":
    from pathlib import Path
    import sys

    import truststore

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from ingestion.firms import ingest
    from utils.api_helpers import Collector
    from utils.config import ROOT, Settings

    truststore.inject_into_ssl()
    client = Collector(ROOT / "data", "firms")
    with client.attempt("FIRMS diagnostic"):
        observations = ingest(client, Settings.load())
        print(observations.groupby("source").size() if len(observations) else "No detections")
    client.session.close()
    if any(event["level"] == "error" for event in client.events):
        raise SystemExit(1)
