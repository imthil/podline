#!/usr/bin/env python3
"""Refresh Podline's separately labeled SalishSea.io report layer."""
import argparse
import csv
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

SOURCE = "https://salishsea.io/datasets/occurrences-v1"
ARCHIVE = "https://salishsea.io/dwca/salishsea-occurrences-v1.zip"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
MAX_DOWNLOAD = 10 * 1024 * 1024
MAX_OCCURRENCES = 80 * 1024 * 1024
WINDOW = timedelta(days=7)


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


def recent_reports(archive, now):
    return archive_reports(archive, now)[:50]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Use a local Darwin Core ZIP for testing")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "data" / "recent-reports.json")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    if args.archive:
        reports = recent_reports(args.archive, now)
    else:
        request = Request(ARCHIVE, headers={"User-Agent": "Podline public reports/1.0"})
        with urlopen(request, timeout=30) as response:
            download = response.read(MAX_DOWNLOAD + 1)
        if len(download) > MAX_DOWNLOAD:
            raise ValueError("Archive download exceeds the supported size")
        reports = recent_reports(io.BytesIO(download), now)
    snapshot = {
        "updated_at": now.isoformat(),
        "source_url": SOURCE,
        "license_url": LICENSE,
        "reports": reports,
    }
    args.output.write_text(json.dumps(snapshot, indent=2) + "\n")
    print(f"Selected {len(reports)} recent, openly licensed orca reports")


if __name__ == "__main__":
    main()
