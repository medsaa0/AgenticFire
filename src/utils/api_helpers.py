"""Bounded retries and immutable, content-addressed source archives."""
from contextlib import contextmanager
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
import time
from uuid import uuid4

import requests


class DataError(ValueError):
    """Safe diagnostic. Never include URLs, response bodies, or credentials."""


def require(condition, message):
    if not condition:
        raise DataError(message)


class Collector:
    def __init__(self, root: Path, source: str, refresh=False):
        self.source = source
        self.session = requests.Session()
        self.folder = root / "raw" / "objects" / source
        self.folder.mkdir(parents=True, exist_ok=True)
        self.refresh = refresh
        self.events = []
        self.files = []
        self.requests = self.hits = 0

    def note(self, label, reason, level="warning"):
        self.events.append(dict(item=label, reason=reason, level=level))
        logging.log(logging.ERROR if level == "error" else logging.WARNING,
                    "%s %s | %s", self.source, label, reason)

    @contextmanager
    def attempt(self, label):
        try:
            yield
        except Exception as exc:
            # requests exceptions can contain the FIRMS key in their URL.
            self.note(label, str(exc) if isinstance(exc, DataError) else type(exc).__name__, "error")

    def request(self, url, **kwargs):
        last = ""
        for attempt in range(3):
            delay = 2 ** attempt
            self.requests += 1
            try:
                response = self.session.get(url, timeout=(12, 60), **kwargs)
                if response.status_code in (200, 206):
                    return response
                last = f"HTTP {response.status_code}"
                if response.status_code not in (408, 429, 500, 502, 503, 504):
                    break
                retry = response.headers.get("Retry-After", "")
                if retry.isdigit():
                    delay = max(delay, int(retry))
                    if delay > 60:
                        last += " | retry later"
                        break
            except requests.RequestException as exc:
                last = type(exc).__name__
            if attempt < 2:
                time.sleep(delay)
        raise DataError(last)

    def save(self, content, suffix):
        name = sha256(content).hexdigest() + suffix
        path = self.folder / name
        if path.exists():
            require(sha256(path.read_bytes()).hexdigest() == path.stem, "Damaged archive object")
        else:
            tmp = self.folder / (uuid4().hex + ".tmp")
            tmp.write_bytes(content)
            if not path.exists():
                tmp.replace(path)
            else:
                tmp.unlink()
        self.files.append(name)
        return name

    def fetch(self, url, params=None, *, ttl=0, csv_key=None):
        # Cache references are disposable, originals are never replaced.
        key = json.dumps([url, params], sort_keys=True, default=str)
        link = self.folder / (sha256(key.encode()).hexdigest() + ".ref")
        if ttl and not self.refresh and link.exists() and time.time() - link.stat().st_mtime < ttl:
            name = link.read_text()
            path = self.folder / name
            if re.fullmatch(r"[a-f0-9]{64}\.json", name) and path.is_file():
                content = path.read_bytes()
                if sha256(content).hexdigest() == path.stem:
                    self.hits += 1
                    self.files.append(name)
                    return json.loads(content)
            self.note("cache", "Invalid cache reference or object, requesting source again")

        response = self.request(url, params=params)
        if csv_key:
            require(csv_key.encode() not in response.content, "FIRMS returned a credential error")
            self.save(response.content, ".csv")
            return response.content
        self.save(response.content, ".json")
        data = response.json()
        require(isinstance(data, (list, dict)) and data and
                not (isinstance(data, dict) and data.get("error")), "Empty or invalid JSON response")
        if ttl:
            tmp = self.folder / (uuid4().hex + ".tmp")
            tmp.write_text(self.files[-1])
            tmp.replace(link)
        return data

    def report(self):
        return dict(requests=self.requests, cache_hits=self.hits,
                    objects=sorted(set(self.files)), events=self.events)
