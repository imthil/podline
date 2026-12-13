#!/usr/bin/env python3
"""Build a local benchmark input from the frozen CWR encounter table."""
import argparse
import csv
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo


PACIFIC = ZoneInfo("America/Los_Angeles")
POD = re.compile(r"([JKL])(?:\s*pod)?", re.IGNORECASE)


def observations(row):
    pod = POD.fullmatch(row["pods_or_ecotype"].strip())
    source = urlsplit(row["link"])
    if not pod or source.scheme != "https" or source.hostname not in {
        "www.whaleresearch.com", "whaleresearch.wixsite.com"
    }:
        return []
    pair = []
    for prefix, suffix in (("begin", "start"), ("end", "end")):
        time = datetime.fromisoformat(f"{row['date']}T{row[f'{prefix}_time']}").replace(tzinfo=PACIFIC)
        lat = float(row[f"{prefix}_latitude"])
        lon = float(row[f"{prefix}_longitude"])
        if not (6 <= time.hour < 21 and 47 <= lat <= 50 and -126 <= lon <= -122):
            return []
        track_id = f"{row['year']}-{row['encounter_number']}"
        pair.append({
            "id": f"{track_id}-{suffix}",
            "track_id": track_id,
            "group": f"{pod[1].upper()} Pod",
            "status": "verified",
            "source": row["link"],
            "observed_at": time.astimezone(timezone.utc).isoformat(),
            "latitude": lat,
            "longitude": lon,
        })
    start, end = pair
    hours = (
        datetime.fromisoformat(end["observed_at"]) - datetime.fromisoformat(start["observed_at"])
    ).total_seconds() / 3600
    north = 111.32 * (end["latitude"] - start["latitude"])
    east = 111.32 * math.cos(math.radians(start["latitude"])) * (end["longitude"] - start["longitude"])
    if not 0.25 <= hours <= 6 or math.hypot(east, north) > 25 * hours:
        return []
    return pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("encounters", type=Path, help="Local TidyTuesday orcas.csv")
    parser.add_argument("output", type=Path, help="Location outside the public GitHub Pages data directory")
    parser.add_argument("--conditions", type=Path, action="append", default=[],
                        help="JSON mapping observation ID to matched feature records")
    args = parser.parse_args()
    matched = {}
    for filename in args.conditions:
        for sighting_id, features in json.loads(filename.read_text()).items():
            matched.setdefault(sighting_id, {}).update(features)
    result = {}
    with args.encounters.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            try:
                pair = observations(row)
            except (ValueError, TypeError):
                continue
            for sighting in pair:
                key = sighting["id"]
                if key in matched:
                    sighting["conditions"] = matched[key]
                result[key] = sighting
    args.output.write_text(json.dumps({"demo": False, "sightings": list(result.values())}) + "\n")
    print(f"{len(result) // 2} single-pod encounters with usable start and end points")


if __name__ == "__main__":
    main()
