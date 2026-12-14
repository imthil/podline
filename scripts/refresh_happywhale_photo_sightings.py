#!/usr/bin/env python3
"""Refresh last documented sightings from Happywhale's published photo-ID archive."""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import tempfile
from datetime import datetime, time, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile
from zoneinfo import ZoneInfo

ARCHIVE_URL = "https://ipt.env.duke.edu/archive.do?r=zd_1718"
DATASET_URL = "https://seamap.env.duke.edu/dataset/1718/html"
DATASET_LICENSE = "https://creativecommons.org/licenses/by-nc/4.0/"
SOURCE = "Happywhale contributors via OBIS-SEAMAP"
INDIVIDUAL_URL = "https://happywhale.com/individual/"
REGIONAL_ZONES = {
    "British Columbia, Canada": ZoneInfo("America/Vancouver"),
    "Washington, United States": ZoneInfo("America/Los_Angeles"),
}
ROW_LICENSES = {
    "https://creativecommons.org/publicdomain/zero/1.0",
    "https://creativecommons.org/licenses/by/4.0",
}
MAX_DOWNLOAD_BYTES = 8_000_000
MAX_OCCURRENCE_BYTES = 45_000_000

# Both the permanent Happywhale ID and its resident name must match the
# reviewed crosswalk. The individual codes come from the OBI public roster:
# https://www.orcabehaviorinstitute.org/meet-the-southern-resident-orcas
# L87 is omitted because one sighting of him cannot establish a specific pod.
RESIDENTS = {
    "34358": ("Blackberry", "J27"),
    "149432": ("Coho", "L108"),
    "21973": ("Comet", "K38"),
    "34359": ("Cookie", "J38"),
    "135946": ("Cousteau", "L113"),
    "138529": ("Crescent", "J58"),
    "34360": ("Echo", "J42"),
    "135944": ("Fluke", "L105"),
    "119030": ("Hy'Shqa", "J37"),
    "149431": ("Ino", "L54"),
    "149430": ("Keta", "L117"),
    "119033": ("Kiki", "J53"),
    "135942": ("Matia", "L77"),
    "24285": ("Mike", "J26"),
    "135943": ("Muncher", "L91"),
    "135947": ("Mystic", "L115"),
    "119022": ("Notch", "J47"),
    "5206": ("Nova", "J51"),
    "144809": ("Ocean Sun", "L25"),
    "127839": ("Opus", "K16"),
    "3820": ("Oreo", "J22"),
    "137096": ("Saturna", "K43"),
    "119025": ("Se-Yi'-Chn", "J45"),
    "5207": ("Shachi", "J19"),
    "135945": ("Sonata", "K35"),
    "21972": ("Spock", "K20"),
    "119026": ("Star", "J46"),
    "119027": ("Suttles", "J40"),
    "119032": ("Sxwyeqόlh", "J59"),
    "119031": ("T'ilem I'nges", "J49"),
    "119023": ("Tahlequah", "J35"),
    "137097": ("Tika", "K33"),
    "119028": ("Tsuchi", "J31"),
}


def photo_timestamp(row: dict[str, str], zone: ZoneInfo) -> datetime | None:
    """Interpret the documented local camera time when the offset is unambiguous."""
    try:
        wall = datetime.fromisoformat(row["eventDate"])
        clock = time.fromisoformat(row["eventTime"])
    except (TypeError, ValueError):
        return None
    if wall.time() != clock or "T" not in row["eventDate"]:
        return None
    if wall.tzinfo is not None:
        return wall.astimezone(timezone.utc) if wall.utcoffset() == wall.astimezone(zone).utcoffset() else None
    local = wall.replace(tzinfo=zone)
    if local.utcoffset() != local.replace(fold=1).utcoffset():
        return None
    return local.astimezone(timezone.utc)


def photo_sighting(row: dict[str, str], now: datetime) -> dict | None:
    if (
        row["scientificName"] != "Orcinus orca"
        or row["occurrenceStatus"] != "present"
        or row["identificationRemarks"] != "Identification Type: Photo Identification"
        or (row["license"] or "").rstrip("/") not in ROW_LICENSES
    ):
        return None
    locality = row["locality"]
    zone = REGIONAL_ZONES.get(locality)
    organism_url = row["organismID"] or ""
    resident = RESIDENTS.get(organism_url.removeprefix(INDIVIDUAL_URL))
    occurrence = row["occurrenceID"] or ""
    if (
        not zone or not resident or not organism_url.startswith(INDIVIDUAL_URL)
        or not re.fullmatch(r"[0-9]+", occurrence)
        or row["catalogNumber"] != f"{organism_url};enc={occurrence}"
    ):
        return None

    name, individual = resident
    try:
        prefix, evidence = row["occurrenceRemarks"].split("; ", 1)
        claim = json.loads(evidence)
        latitude = float(row["decimalLatitude"])
        longitude = float(row["decimalLongitude"])
    except (AttributeError, TypeError, ValueError):
        return None
    if (
        prefix != "Photo identification"
        or not isinstance(claim, dict)
        or str(claim.get("organism_name")).casefold() != f"{name} (SRKW)".casefold()
        or claim.get("organism_id") != organism_url
        or not (47 <= latitude <= 50.5 and -126 <= longitude <= -122)
    ):
        return None
    observed = photo_timestamp(row, zone)
    if observed is None or observed > now:
        return None

    return {
        "id": f"happywhale-{occurrence}",
        "group": f"{individual[0]} Pod",
        "individual_ids": [individual],
        "observed_at": observed.isoformat().replace("+00:00", "Z"),
        "latitude": round(latitude, 2),
        "longitude": round(longitude, 2),
        "status": "verified",
        "photo_identified": True,
        "approximate": True,
        "source": SOURCE,
        "source_url": row["catalogNumber"],
        "locality": locality,
    }


def archive_sightings(archive: Path | io.BytesIO, now: datetime) -> list[dict]:
    """Read bounded factual sighting metadata from the attributed Darwin Core ZIP."""
    sightings: dict[tuple, dict] = {}
    with ZipFile(archive) as zipped:
        occurrence_info = zipped.getinfo("occurrence.txt")
        metadata_info = zipped.getinfo("eml.xml")
        if occurrence_info.file_size > MAX_OCCURRENCE_BYTES or metadata_info.file_size > 500_000:
            raise ValueError("Happywhale archive exceeds the supported size")
        if b"(CC-BY-NC) 4.0 License" not in zipped.read(metadata_info):
            raise ValueError("Expected attribution and noncommercial archive terms")

        with io.TextIOWrapper(zipped.open(occurrence_info), encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            required = {
                "scientificName", "occurrenceStatus", "identificationRemarks", "license",
                "locality", "organismID", "occurrenceID", "catalogNumber", "occurrenceRemarks",
                "decimalLatitude", "decimalLongitude", "eventDate", "eventTime",
            }
            if not required.issubset(reader.fieldnames or ()):
                raise ValueError("Happywhale occurrence table does not contain the expected evidence fields")
            for row in reader:
                sighting = photo_sighting(row, now)
                if sighting is None:
                    continue
                key = tuple(sighting[field] for field in ("group", "observed_at", "latitude", "longitude"))
                previous = sightings.setdefault(key, sighting)
                if previous is not sighting:
                    previous["individual_ids"] = sorted(set(previous["individual_ids"] + sighting["individual_ids"]))
    return sorted(sightings.values(), key=lambda sighting: sighting["observed_at"], reverse=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Use a locally downloaded Darwin Core ZIP")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    archive = args.archive
    if archive is None:
        request = Request(ARCHIVE_URL, headers={"User-Agent": "Podline noncommercial research/1.0"})
        with urlopen(request, timeout=30) as response:
            body = response.read(MAX_DOWNLOAD_BYTES + 1)
        if len(body) > MAX_DOWNLOAD_BYTES:
            raise ValueError("Happywhale ZIP exceeds the supported download size")
        archive = io.BytesIO(body)

    now = datetime.now(timezone.utc)
    latest_by_pod: dict[str, dict] = {}
    for sighting in archive_sightings(archive, now):
        latest_by_pod.setdefault(sighting["group"], sighting)
    if not latest_by_pod:
        raise ValueError("Happywhale archive did not contain any usable photo-ID sightings")

    snapshot = {
        "updated_at": now.isoformat(),
        "source_url": DATASET_URL,
        "source": SOURCE,
        "license_url": DATASET_LICENSE,
        "sightings": list(latest_by_pod.values()),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.output.parent, delete=False) as output:
        temporary = Path(output.name)
        json.dump(snapshot, output, indent=2)
        output.write("\n")
    temporary.replace(args.output)
    print(f"Refreshed photo-identified sightings for {len(latest_by_pod)} Southern Resident pods")


if __name__ == "__main__":
    main()
