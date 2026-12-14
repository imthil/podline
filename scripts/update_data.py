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

if __package__:
    from .photo_route_validation import validated_photo_routes
else:
    from photo_route_validation import validated_photo_routes

ROOT = Path(__file__).resolve().parents[1]
SIGHTINGS = ROOT / "data" / "sightings.json"
FORECAST = ROOT / "data" / "forecast.json"
CURRENTS = ROOT / "data" / "currents.json"
PHOTO_SIGHTINGS = Path(__file__).with_name("photo_sightings.json")
HAPPYWHALE_SIGHTINGS = ROOT / ".podline" / "happywhale-sightings.json"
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


def fetch_partner_sightings(url: str) -> list[dict]:
    """Read an authorized export of public-ready, vetted pod observations."""
    if urllib.parse.urlsplit(url).scheme != "https":
        raise ValueError("The partner export must use HTTPS")
    return verify_sightings(get_json(url))


def verify_sightings(data: dict) -> list[dict]:
    if data.get("demo") or not isinstance(data.get("sightings"), list):
        raise ValueError("Expected a real sightings array")
    vetted = {}
    conflicts = set()
    now = datetime.now(timezone.utc)
    for row in data["sightings"]:
        try:
            if row["status"] != "verified":
                continue
            record_id, group, source = (row[key].strip() for key in ("id", "group", "source"))
            if not all((record_id, group, source)):
                continue
            observed = timestamp(row["observed_at"])
            if observed.tzinfo is None or observed > now:
                continue
            lat, lon = row["latitude"], row["longitude"]
            if not (47 <= lat <= 50.5 and -126 <= lon <= -122):
                continue
            record = {
                "id": record_id, "group": group, "source": source,
                "observed_at": observed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "latitude": lat, "longitude": lon, "status": "verified",
            }
            for field in ("locality", "reference", "track_id"):
                if isinstance(row.get(field), str) and row[field].strip():
                    record[field] = row[field].strip()
            if isinstance(row.get("source_url"), str) and urllib.parse.urlsplit(row["source_url"]).scheme == "https":
                record["source_url"] = row["source_url"]
            if isinstance(row.get("approximate"), bool):
                record["approximate"] = row["approximate"]
            if row.get("photo_identified") is True:
                if "source_url" not in record:
                    continue
                record.update(photo_identified=True, verification="Photo-identified")
                identifiers = row.get("individual_ids")
                if isinstance(identifiers, list):
                    record["individual_ids"] = sorted({value.strip() for value in identifiers if isinstance(value, str) and value.strip()})
                for field in ("available_at", "location_accuracy_m"):
                    if field in row:
                        record[field] = row[field]
            if record_id in vetted and vetted[record_id] != record:
                conflicts.add(record_id)
            vetted[record_id] = record
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    records = [row for key, row in vetted.items() if key not in conflicts]
    if not records:
        raise ValueError("The export has no usable vetted pod observations")
    return records


def reviewed_photo_sightings() -> list[dict]:
    review = json.loads(PHOTO_SIGHTINGS.read_text())
    rows = []
    for entry in review["sightings"]:
        source = review["sources"][entry["source_key"]]
        if not entry.get("individual_ids"):
            raise ValueError("Reviewed photo sightings require a published individual ID")
        rows.append({
            **entry, "source": source["name"], "source_url": source["url"],
            "reference": source.get("reference"), "photo_identified": True, "status": "verified",
        })
    return [{**row, "reviewed_photo": True} for row in verify_sightings({"sightings": rows})]


def destination(lat: float, lon: float, east_km: float, north_km: float) -> tuple[float, float]:
    return lat + north_km / 111.32, lon + east_km / (111.32 * math.cos(math.radians(lat)))


def timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def build_forecast(sightings: list[dict], *, demo: bool = False) -> dict | None:
    verified = sorted(
        (s for s in sightings if s["status"] == "verified" and s.get("group")),
        key=lambda s: timestamp(s["observed_at"]),
    )
    if len(verified) < 2:
        return None
    b = verified[-1]
    latest_time = timestamp(b["observed_at"])
    age = (datetime.now(timezone.utc) - latest_time).total_seconds() / 3600
    if not demo and not 0 <= age < 6:
        return None
    track = [
        row for row in verified if row["group"] == b["group"]
        and (latest_time - timestamp(row["observed_at"])).total_seconds() <= 12 * 3600
    ]
    segments = []
    for start, end in zip(track, track[1:]):
        end_time = timestamp(end["observed_at"])
        hours = (end_time - timestamp(start["observed_at"])).total_seconds() / 3600
        if not 0.25 <= hours <= 6:
            continue
        north = (end["latitude"] - start["latitude"]) * 111.32 / hours
        east = (end["longitude"] - start["longitude"]) * 111.32 * math.cos(math.radians(end["latitude"])) / hours
        age_hours = (latest_time - end_time).total_seconds() / 3600
        segments.append((east, north, 0.5 ** (age_hours / 3)))
    if not segments or not 0.25 <= (latest_time - timestamp(track[-2]["observed_at"])).total_seconds() / 3600 <= 6:
        return None
    total_weight = sum(weight for _, _, weight in segments)
    east = sum(east * weight for east, _, weight in segments) / total_weight
    north = sum(north * weight for _, north, weight in segments) / total_weight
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
        "segments_used": len(segments),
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
    saved = [s for s in data["sightings"] if s["status"] == "verified"]
    partner_records = [] if data.get("archive") else [row for row in saved if not row.get("reviewed_photo")]
    try:
        reviewed = reviewed_photo_sightings()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Reviewed photo refresh skipped ({type(exc).__name__})")
        reviewed = [row for row in saved if row.get("reviewed_photo") or data.get("archive")]
    if HAPPYWHALE_SIGHTINGS.is_file():
        try:
            records = verify_sightings(json.loads(HAPPYWHALE_SIGHTINGS.read_text()))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"Open photo metadata skipped ({type(exc).__name__})")
        else:
            reviewed.extend({
                **record, "reviewed_photo": True, "approximate": True,
                "verification": "Photo-identified member",
                "dataset_url": "https://seamap.env.duke.edu/dataset/1718/html",
                "license_url": "https://creativecommons.org/licenses/by-nc/4.0/",
            } for record in records if record.get("photo_identified"))
    if partner_url := os.getenv("PODLINE_SIGHTINGS_URL"):
        try:
            records = fetch_partner_sightings(partner_url)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            print(f"Verified feed refresh skipped ({type(exc).__name__})")
        else:
            partner_records = records
            data["demo"] = False
            print(f"Loaded {len(partner_records)} vetted pod observations")
    try:
        historical = fetch_obis()
    except Exception as exc:  # Keep the last usable site when an upstream service is unavailable.
        print(f"OBIS refresh skipped: {exc}")
        historical = [s for s in data["sightings"] if s["status"] == "historical"]
    now = datetime.now(timezone.utc)
    records = {row["id"]: row for row in partner_records}
    if not data.get("demo"):
        for row in reviewed:
            records.setdefault(row["id"], row)
    verified = sorted(records.values(), key=lambda row: timestamp(row["observed_at"]), reverse=True)
    data.update({"updated_at": now.isoformat(), "archive": not partner_records, "sightings": verified + historical})
    SIGHTINGS.write_text(json.dumps(data, indent=2) + "\n")

    legacy_tracks = {}
    for row in partner_records:
        if not row.get("photo_identified") and not row.get("approximate"):
            legacy_tracks.setdefault(row["group"], []).append(row)
    routes = {}
    for group, track in legacy_tracks.items():
        if route := build_forecast(track, demo=data.get("demo", False)):
            routes[group] = route
    if not data.get("demo"):
        routes.update(validated_photo_routes(verified, now=now))
    latest_route = next((routes[row["group"]] for row in verified if row["group"] in routes), None)
    forecast = {**latest_route, "by_pod": routes} if latest_route else None
    FORECAST.write_text(json.dumps(forecast, indent=2) + "\n")


if __name__ == "__main__":
    main()
