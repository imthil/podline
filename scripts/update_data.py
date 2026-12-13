#!/usr/bin/env python3
"""Refresh public OBIS occurrences and rebuild a transparent baseline outlook."""
from __future__ import annotations

import json
import math
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIGHTINGS = ROOT / "data" / "sightings.json"
FORECAST = ROOT / "data" / "forecast.json"
CURRENTS = ROOT / "data" / "currents.json"
CURRENT_SOURCE = "https://upwell.pfeg.noaa.gov/erddap/griddap/ucsdHfrW6"


def get_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": "podline-github-pages/0.1"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def fetch_obis() -> list[dict]:
    params = urllib.parse.urlencode({
        "scientificname": "Orcinus orca", "geometry": "POLYGON((-125 47,-122 47,-122 50,-125 50,-125 47))", "size": 50
    })
    payload = get_json(f"https://api.obis.org/v3/occurrence?{params}")
    rows = []
    for item in payload.get("results", []):
        if item.get("decimalLatitude") is None or item.get("decimalLongitude") is None or not item.get("eventDate"):
            continue
        rows.append({
            "id": f"obis-{item.get('id', len(rows))}", "group": None,
            "observed_at": item["eventDate"], "latitude": item["decimalLatitude"],
            "longitude": item["decimalLongitude"], "status": "historical",
            "source": f"OBIS · {item.get('datasetName', 'marine occurrence')}"
        })
    return rows


def fetch_currents() -> dict:
    bounds = "[(last)][(47.8):(49.2)][(-125.5):(-123.0)]"
    query = urllib.parse.quote(f"water_u{bounds},water_v{bounds}", safe=",")
    rows = get_json(f"{CURRENT_SOURCE}.json?{query}")["table"]["rows"]
    vectors = []
    for time, lat, lon, east, north in rows:
        if all(isinstance(v, (int, float)) and math.isfinite(v) and abs(v) < 10 for v in (east, north)):
            vectors.append(dict(latitude=lat, longitude=lon, east_ms=east, north_ms=north))
    if not vectors:
        raise ValueError("No usable NOAA current vectors")
    return dict(observed_at=rows[0][0], vectors=vectors)


def destination(lat: float, lon: float, east_km: float, north_km: float) -> tuple[float, float]:
    return lat + north_km / 111.32, lon + east_km / (111.32 * math.cos(math.radians(lat)))


def build_forecast(sightings: list[dict]) -> dict | None:
    verified = sorted((s for s in sightings if s["status"] == "verified" and s.get("group")), key=lambda s: s["observed_at"])
    if len(verified) < 2:
        return None
    a, b = verified[-2:]
    t1, t2 = (datetime.fromisoformat(x["observed_at"].replace("Z", "+00:00")) for x in (a, b))
    hours = max((t2 - t1).total_seconds() / 3600, 0.5)
    north = (b["latitude"] - a["latitude"]) * 111.32 / hours
    east = (b["longitude"] - a["longitude"]) * 111.32 * math.cos(math.radians(b["latitude"])) / hours
    # Optional current inputs are km/h; keep influence deliberately small.
    east += float(os.getenv("CURRENT_EAST_KMH", "0")) * 0.2
    north += float(os.getenv("CURRENT_NORTH_KMH", "0")) * 0.2
    speed = math.hypot(east, north)
    angle = (math.degrees(math.atan2(east, north)) + 360) % 360
    labels = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"]
    label = labels[round(angle / 45) % 8]
    path = []
    for hour in (0, 2, 4, 6):
        lat, lon = destination(b["latitude"], b["longitude"], east * hour, north * hour)
        path.append({"hours": hour, "latitude": round(lat, 5), "longitude": round(lon, 5), "uncertainty_km": 1.5 + 0.3 * hour ** 2})
    return {
        "group": b["group"], "generated_at": datetime.now(timezone.utc).isoformat(), "generated_from": b["observed_at"],
        "confidence": "low", "heading_label": label, "speed_kmh": round(speed, 1),
        "current": {"direction_label": "not loaded", "speed_kmh": 0, "source": "Set by regional current ingestion"},
        "summary": f"If the recent track continues, the group may move {label}. The possible area widens quickly after three hours.",
        "path": path
    }


def main() -> None:
    try:
        currents = fetch_currents()
    except Exception as exc:
        print(f"NOAA refresh skipped: {exc}")
    else:
        CURRENTS.write_text(json.dumps(currents) + "\n")
    data = json.loads(SIGHTINGS.read_text())
    partner_records = [s for s in data["sightings"] if s["status"] == "verified"]
    try:
        historical = fetch_obis()
    except Exception as exc:  # Keep the last usable site when an upstream service is unavailable.
        print(f"OBIS refresh skipped: {exc}")
        historical = [s for s in data["sightings"] if s["status"] == "historical"]
    data.update({"updated_at": datetime.now(timezone.utc).isoformat(), "sightings": partner_records + historical})
    SIGHTINGS.write_text(json.dumps(data, indent=2) + "\n")
    if forecast := build_forecast(data["sightings"]):
        FORECAST.write_text(json.dumps(forecast, indent=2) + "\n")


if __name__ == "__main__":
    main()
