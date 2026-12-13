#!/usr/bin/env python3
"""Refresh Podline's separately labeled SalishSea.io report layer."""
import argparse
import csv
import io
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from math import asin, ceil, cos, radians, sin, sqrt
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

SOURCE = "https://salishsea.io/datasets/occurrences-v1"
ARCHIVE = "https://salishsea.io/dwca/salishsea-occurrences-v1.zip"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
MAX_DOWNLOAD = 10 * 1024 * 1024
MAX_OCCURRENCES = 80 * 1024 * 1024
WINDOW = timedelta(days=14)
GROUP_DISTANCE_KM = 8
MAX_GROUPS = 12
DATA = Path(__file__).resolve().parents[1] / "data"


def archive_reports(archive, now, window=WINDOW):
    reports = {}
    with ZipFile(archive) as data:
        entry = data.getinfo("occurrence.txt")
        if entry.file_size > MAX_OCCURRENCES:
            raise ValueError("Occurrence table exceeds the supported size")
        with data.open(entry) as occurrence:
            rows = csv.DictReader(io.TextIOWrapper(occurrence, encoding="utf-8-sig"), delimiter="\t")
            required = {"occurrenceID", "eventDate", "scientificName", "decimalLatitude",
                        "decimalLongitude", "datasetName", "license", "occurrenceStatus"}
            if not required.issubset(rows.fieldnames or []):
                raise ValueError("Occurrence table is missing expected fields")
            for row in rows:
                if (row["scientificName"] or "").split()[:2] != ["Orcinus", "orca"]:
                    continue
                if (row["occurrenceStatus"] or "").lower() != "present":
                    continue
                if row["license"] not in {LICENSE, LICENSE + "legalcode"}:
                    continue
                record_id = row["occurrenceID"]
                if not record_id:
                    continue
                try:
                    reported = datetime.fromisoformat(row["eventDate"].replace("Z", "+00:00"))
                    lat = float(row["decimalLatitude"])
                    lon = float(row["decimalLongitude"])
                except (TypeError, ValueError, AttributeError):
                    continue
                if reported.tzinfo is None or reported > now or (window is not None and reported < now - window):
                    continue
                if not (47 <= lat <= 50.5 and -126 <= lon <= -122):
                    continue
                reports[record_id] = {
                    "id": record_id,
                    "reported_at": reported.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "latitude": round(lat, 2),
                    "longitude": round(lon, 2),
                    "source": row["datasetName"] or "SalishSea.io",
                    "locality": row.get("locality") or "",
                }
    return sorted(reports.values(), key=lambda r: r["reported_at"], reverse=True)


def distance_km(a, b):
    a_lat, b_lat = radians(a["latitude"]), radians(b["latitude"])
    delta_lon = radians(b["longitude"] - a["longitude"])
    arc = sin((b_lat - a_lat) / 2) ** 2 + cos(a_lat) * cos(b_lat) * sin(delta_lon / 2) ** 2
    return 6371 * 2 * asin(sqrt(arc))


def group_reports(reports):
    pending = list(reports)
    groups = []
    while pending and len(groups) < MAX_GROUPS:
        seed, *others = pending
        members, pending = [seed], []
        for report in others:
            (members if distance_km(seed, report) <= GROUP_DISTANCE_KM else pending).append(report)

        locations = Counter(report["locality"] for report in members if report["locality"])
        center = {
            name: round(sum(report[name] for report in members) / len(members), 2)
            for name in ("latitude", "longitude")
        }
        # Add a coordinate-rounding margin to the distance to the farthest report.
        radius = max(distance_km(center, report) for report in members) + 0.8
        groups.append({
            **center,
            "label": locations.most_common(1)[0][0] if locations else "Salish Sea",
            "latest_at": seed["reported_at"],
            "report_count": len(members),
            "radius_km": ceil(radius * 10) / 10,
            "sources": sorted({report["source"] for report in members}),
        })
    return groups


def save_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--archive", type=Path, help="Use a local Darwin Core ZIP for testing")
    source.add_argument("--from-snapshot", type=Path, help="Use an earlier snapshot if the source is unreachable")
    parser.add_argument("--output", type=Path, default=DATA / "recent-reports.json")
    parser.add_argument("--groups-output", type=Path, default=DATA / "report-groups.json")
    parser.add_argument("--history", type=Path, help="Write the full model input outside the public data directory")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    updated_at = now.isoformat()
    if args.from_snapshot:
        snapshot = json.loads(args.from_snapshot.read_text())
        updated_at = snapshot["updated_at"]
        reports = snapshot["reports"]
    else:
        archive = args.archive
        if archive is None:
            request = Request(ARCHIVE, headers={"User-Agent": "Podline public reports/1.0"})
            with urlopen(request, timeout=30) as response:
                download = response.read(MAX_DOWNLOAD + 1)
            if len(download) > MAX_DOWNLOAD:
                raise ValueError("Archive download exceeds the supported size")
            archive = io.BytesIO(download)
        reports = archive_reports(archive, now, window=None if args.history else WINDOW)
        if args.history:
            save_json(args.history, reports)

    recent = [
        report for report in reports
        if now - WINDOW <= datetime.fromisoformat(report["reported_at"].replace("Z", "+00:00")) <= now
    ]
    recent.sort(key=lambda report: report["reported_at"], reverse=True)
    provenance = {
        "updated_at": updated_at,
        "source_url": SOURCE,
        "license_url": LICENSE,
    }
    save_json(args.output, {**provenance, "reports": recent[:50]})
    groups = group_reports(recent)
    save_json(args.groups_output, {
        **provenance,
        "window_days": WINDOW.days,
        "report_count": len(recent),
        "groups": groups,
    })
    print(f"Summarized {len(recent)} openly licensed reports in {len(groups)} map groups")


if __name__ == "__main__":
    main()
