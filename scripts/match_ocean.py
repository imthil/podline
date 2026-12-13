#!/usr/bin/env python3
"""Download fixed NOAA station archives and match them to sightings offline."""
from __future__ import annotations

import argparse
from calendar import monthrange
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


API = "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
# NOAA stations were chosen to sample the straits, San Juan Islands, and Puget
# Sound. Downloads use complete calendar periods and never read sightings.
TEMP_STATIONS = {
    "9443090": (48.370, -124.601),  # Neah Bay
    "9444090": (48.125, -123.440),  # Port Angeles
    "9444900": (48.112, -122.760),  # Port Townsend
    "9449880": (48.545, -123.012),  # Friday Harbor
    "9449424": (48.863, -122.759),  # Cherry Point
    "9447130": (47.603, -122.339),  # Seattle
}
CURRENT_STATIONS = {
    "PUG1641": (48.300, -124.037, 36),  # West Juan de Fuca
    "PUG1640": (48.223, -123.532, 9),   # Race Rocks
    "PUG1724": (48.498, -123.160, 27),  # South Haro
    "PUG1718": (48.589, -123.226, 29),  # Haro
    "PUG1717": (48.691, -123.245, 28),  # Boundary Pass
    "PUG1726": (48.939, -123.165, 11),  # Strait of Georgia
    "PUG1702": (48.458, -122.750, 9),   # Rosario Strait
    "PUG1624": (48.157, -122.726, 8),   # Admiralty Inlet
    "PUG1503": (47.807, -122.444, 15),  # Central Puget Sound
}


def download_period(job):
    product, station, year, month = job
    current = product == "currents_predictions"
    params = {
        "product": product, "station": station,
        "begin_date": f"{year}{month:02}01" if month else f"{year}0101",
        "end_date": f"{year}{month:02}{monthrange(year, month)[1]}" if month else f"{year}1231",
        "interval": "60" if current else "h",
        "time_zone": "gmt", "units": "metric", "format": "json", "application": "Podline",
    }
    if current:
        params.update(vel_type="speed_dir", bin=CURRENT_STATIONS[station][2])
    request = Request(f"{API}?{urlencode(params)}", headers={"User-Agent": "Podline historical evaluation"})
    try:
        with urlopen(request, timeout=20) as response:
            payload = json.load(response)
        if current:
            rows = payload.get("current_predictions", {}).get("cp", [])
            samples = {}
            for row in rows:
                speed = float(row["Speed"]) / 100  # NOAA metric predictions are in cm/s
                bearing = math.radians(float(row["Direction"]))
                if math.isfinite(speed) and 0 <= speed <= 10 and math.isfinite(bearing):
                    samples[row["Time"]] = [round(speed * math.sin(bearing), 4), round(speed * math.cos(bearing), 4)]
        else:
            samples = {}
            for row in payload.get("data", []):
                if row.get("f") != "0,0,0" or not row.get("v"):
                    continue
                value = float(row["v"])
                if math.isfinite(value) and 0 < value < 40:
                    samples[row["t"]] = value
        return samples, None if samples else "no_data"
    except (URLError, TimeoutError, ValueError, KeyError):
        return {}, "request_failed"


def download(args):
    if args.last_year < args.first_year:
        raise ValueError("The last year must be at least the first year")
    years = range(args.first_year, args.last_year + 1)
    products = defaultdict(lambda: defaultdict(dict))
    jobs = [("water_temperature", station, year, 0) for year in years for station in TEMP_STATIONS]
    if not args.temperature_only:
        jobs += [
            ("currents_predictions", station, year, month)
            for year in years for month in range(1, 13) for station in CURRENT_STATIONS
        ]
    counts = Counter()
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        for job, (samples, error) in zip(jobs, executor.map(download_period, jobs)):
            product, station, _, _ = job
            products[product][station].update(samples)
            counts[product] += len(samples)
            if error:
                counts[error] += 1
    print(json.dumps({"periods": len(jobs), **counts}, sort_keys=True))
    if not any(samples for product in products.values() for samples in product.values()):
        raise RuntimeError("NOAA returned no usable records; the archive was left unchanged")
    args.archive.write_text(json.dumps(products, separators=(",", ":")) + "\n")


def nearby(stations, record, cutoff_km):
    latitude, longitude = float(record["latitude"]), float(record["longitude"])
    if not math.isfinite(latitude) or not math.isfinite(longitude):
        raise ValueError("Sighting has non-finite coordinates")
    scale = math.cos(math.radians(latitude))
    distances = []
    for station, (lat, lon, *_) in stations.items():
        distance = 111.2 * math.hypot(lat - latitude, scale * (lon - longitude))
        if distance <= cutoff_km:
            distances.append((distance, station))
    return sorted(distances)


def available_sample(stations, series, record, hour, cutoff_km):
    key = hour.strftime("%Y-%m-%d %H:%M")
    for _, station in nearby(stations, record, cutoff_km):
        if key in series.get(station, {}):
            return station, series[station][key]
    return None


def feature(value, hour, available, source):
    return {"value": value, "observed_at": hour.isoformat(), "available_at": available.isoformat(), "source": source}


def match(args):
    archive = json.loads(args.archive.read_text())
    source = json.loads(args.observations.read_text())
    rows = source if isinstance(source, list) else source["sightings"]
    rows = [row for row in rows if row.get("status") == "verified"]
    if len(rows) != len({row["id"] for row in rows}):
        raise ValueError("Duplicate verified sighting IDs")
    counts = Counter()
    output = {}
    for row in rows:
        when = datetime.fromisoformat(row["observed_at"].replace("Z", "+00:00"))
        if when.utcoffset() is None:
            raise ValueError("Sighting timestamps must have a timezone")
        hour = when.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
        # Model availability conservatively, because the archived station
        # records do not retain actual historical publication timestamps.
        sample_hour = hour - timedelta(hours=1)
        values = {}
        temp = available_sample(TEMP_STATIONS, archive.get("water_temperature", {}), row, sample_hour, 28)
        if temp:
            station, observed = temp
            values["temperature_c"] = feature(observed, sample_hour, hour, f"NOAA CO-OPS {station} water temperature")
        current = available_sample(CURRENT_STATIONS, archive.get("currents_predictions", {}), row, hour, 15)
        if current:
            station, (east, north) = current
            citation = f"NOAA CO-OPS {station} harmonic tidal current prediction, bin {CURRENT_STATIONS[station][2]}"
            values["current_east_ms"] = feature(east, hour, hour, citation)
            values["current_north_ms"] = feature(north, hour, hour, citation)
        if values:
            output[row["id"]] = values
            counts.update(values.keys())
    args.features.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"observations": len(rows), "matched": len(output), **counts}, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(required=True)
    downloader = modes.add_parser("download", help="Download full calendar periods without reading any sightings")
    downloader.add_argument("archive", type=Path)
    downloader.add_argument("--first-year", type=int, required=True)
    downloader.add_argument("--last-year", type=int, required=True)
    downloader.add_argument("--temperature-only", action="store_true")
    downloader.add_argument("--workers", type=int, default=8, choices=range(1, 13), metavar="1–12")
    downloader.set_defaults(run=download)
    matcher = modes.add_parser("match", help="Match sightings locally without network access")
    matcher.add_argument("archive", type=Path)
    matcher.add_argument("observations", type=Path)
    matcher.add_argument("features", type=Path, help="Output JSON contains no coordinates")
    matcher.set_defaults(run=match)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
