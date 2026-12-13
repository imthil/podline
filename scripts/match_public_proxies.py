#!/usr/bin/env python3
"""Match historical Albion catch and mapped ferry corridors locally."""
import argparse
import json
import math
import re
from datetime import datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo


PACIFIC = ZoneInfo("America/Los_Angeles")
ALBION = "DFO Albion Chinook daily catch per thousand fathom-minutes"
FERRY = "WSDOT mapped ferry route proximity (static proxy, not ferry activity)"


class TableRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag == "td" and self.row is not None:
            self.cell = []

    def handle_data(self, text):
        if self.cell is not None:
            self.cell.append(text)

    def handle_endtag(self, tag):
        if tag == "td" and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None


def catch_by_day(reports):
    result = {}
    for report in reports:
        parser = TableRows()
        parser.feed(report.read_text(errors="replace"))
        for row in parser.rows:
            if len(row) != 10 or not re.fullmatch(r"\d{1,2} [A-Z][a-z]{2} \d{4}", row[0]):
                continue
            try:
                date = datetime.strptime(row[0], "%d %b %Y").date()
                catch = sum(int(row[i].replace(",", "")) for i in (2, 6))
                effort = sum(int(row[i].replace(",", "")) for i in (4, 8))
            except ValueError:
                continue
            if effort > 0:
                result[date] = 1000 * catch / effort
    return result


def distance_to_routes(lat, lon, segments):
    long_scale = 111.32 * math.cos(math.radians(lat))
    best = math.inf
    for a, b in segments:
        x, y = (a[0] - lon) * long_scale, (a[1] - lat) * 111.32
        dx, dy = (b[0] - a[0]) * long_scale, (b[1] - a[1]) * 111.32
        length_sq = dx * dx + dy * dy
        u = max(0, min(1, -(x * dx + y * dy) / length_sq)) if length_sq else 0
        best = min(best, math.hypot(x + u * dx, y + u * dy))
    return best


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("encounters", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--albion", type=Path, nargs="*", default=[])
    parser.add_argument("--routes", type=Path)
    parser.add_argument("--prey-lag-days", type=int, default=2, choices=range(2, 6))
    args = parser.parse_args()
    catch = catch_by_day(args.albion)
    segments = []
    if args.routes:
        for feature in json.loads(args.routes.read_text())["features"]:
            geom = feature.get("geometry")
            if not geom or geom["type"] not in {"LineString", "MultiLineString"}:
                continue
            lines = geom["coordinates"] if geom["type"] == "MultiLineString" else [geom["coordinates"]]
            segments.extend((a, b) for line in lines for a, b in zip(line, line[1:]))
    matched = {}
    for row in json.loads(args.encounters.read_text())["sightings"]:
        if not row["id"].endswith("-start"):
            continue
        when = datetime.fromisoformat(row["observed_at"]).astimezone(PACIFIC)
        conditions = {}
        for lag in range(args.prey_lag_days, 8):
            date = when.date() - timedelta(days=lag)
            if date in catch:
                observed = datetime.combine(date + timedelta(days=1), datetime.min.time(), PACIFIC)
                available = observed + timedelta(days=args.prey_lag_days - 1)
                conditions["prey_index"] = {
                    "value": catch[date], "source": ALBION,
                    "observed_at": observed.isoformat(), "available_at": available.isoformat(),
                }
                break
        # Use post-2020 encounters for the documented 2020 route product.
        if segments and when.year > 2020:
            distance = distance_to_routes(row["latitude"], row["longitude"], segments)
            conditions["ferry_route_distance_km"] = {
                "value": distance, "source": FERRY,
                "observed_at": "2020-12-31T00:00:00Z", "available_at": "2020-12-31T00:00:00Z",
            }
        if conditions:
            matched[row["id"]] = conditions
    args.output.write_text(json.dumps(matched) + "\n")
    print(f"{len(catch)} sampled catch dates, {len(matched)} encounter origins with at least one proxy")


if __name__ == "__main__":
    main()
