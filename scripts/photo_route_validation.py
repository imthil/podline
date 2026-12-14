#!/usr/bin/env python3
"""Replay accurately located photo-ID tracks before producing a one-hour projection."""
from __future__ import annotations

import argparse
import json
import math
import random
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo


PACIFIC = ZoneInfo("America/Los_Angeles")
HORIZON = timedelta(hours=1)
TARGET_WINDOW = timedelta(minutes=15)
MIN_LEG = timedelta(minutes=15)
MAX_LEG = timedelta(hours=6)
MAX_ISSUE_DELAY = timedelta(minutes=30)
MAX_ACCURACY_M = 500
MAX_SPEED_KMH = 25
MIN_CASES = 20
MIN_DAYS = 12
MIN_TRACKS = 3
MIN_GAIN_KM = 0.5
MIN_RELATIVE_GAIN = 0.05
MIN_INCUMBENT_GAIN_KM = 0.25
KM_PER_DEGREE = 111.32


@dataclass(frozen=True)
class Point:
    observed: datetime
    available: datetime
    original_time: str
    latitude: float
    longitude: float
    accuracy_m: float


@dataclass
class Track:
    group: str
    publisher: str
    track_id: str
    points: list[Point]
    times: list[datetime]


def timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("A timestamp must include its UTC offset")
    return parsed.astimezone(timezone.utc)


def tracks_from(sightings: list[dict], now: datetime) -> list[Track]:
    points_by_track = defaultdict(lambda: defaultdict(list))
    for row in sightings:
        if not isinstance(row, dict) or row.get("status") != "verified" or row.get("demo"):
            continue
        if row.get("photo_identified") is not True or row.get("approximate") is not False:
            continue
        try:
            group, track_id = row["group"].strip(), row["track_id"].strip()
            source = urlsplit(row["source_url"])
            if not group or not track_id or source.scheme != "https" or not source.hostname:
                continue
            accuracy, lat, lon = row["location_accuracy_m"], row["latitude"], row["longitude"]
            if not all(type(value) in (float, int) and math.isfinite(value) for value in (accuracy, lat, lon)):
                continue
            if not (0 < accuracy <= MAX_ACCURACY_M and 47 <= lat <= 50.5 and -126 <= lon <= -122):
                continue
            original_time = row["observed_at"]
            observed, available = timestamp(original_time), timestamp(row["available_at"])
            if not observed <= available <= now:
                continue
        except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
            continue
        publisher = row.get("source")
        publisher = publisher.strip() if isinstance(publisher, str) else ""
        key = (group, f"{source.hostname}:{publisher}", track_id)
        points_by_track[key][observed].append(Point(observed, available, original_time, lat, lon, accuracy))

    tracks = []
    for (group, publisher, track_id), records in sorted(points_by_track.items()):
        points = []
        for _, same_time in sorted(records.items()):
            if len({(point.latitude, point.longitude) for point in same_time}) == 1:
                points.append(min(same_time, key=lambda point: (point.available, point.accuracy_m, point.original_time)))
        if points:
            tracks.append(Track(group, publisher, track_id, points, [point.observed for point in points]))
    return tracks


def displacement(start: Point, end: Point) -> tuple[float, float]:
    lat = math.radians((start.latitude + end.latitude) / 2)
    return ((end.longitude - start.longitude) * KM_PER_DEGREE * math.cos(lat),
            (end.latitude - start.latitude) * KM_PER_DEGREE)


def known_velocity(track: Track, index: int, issue: datetime) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """Return last-leg and weighted-velocity estimates from the same available track."""
    origin = track.points[index]
    floor = bisect_left(track.times, origin.observed - 2 * MAX_LEG)
    known = [point for point in track.points[floor:index + 1] if point.available <= issue]
    if len(known) < 2 or not MIN_LEG <= origin.observed - known[-2].observed <= MAX_LEG:
        return None
    previous = known[-2]
    if math.hypot(*displacement(previous, origin)) * 1000 <= previous.accuracy_m + origin.accuracy_m:
        return None
    segments = []
    for start, end in zip(known, known[1:]):
        elapsed = end.observed - start.observed
        if MIN_LEG <= elapsed <= MAX_LEG:
            hours = elapsed / HORIZON
            # Use the incumbent's destination latitude, duration limits and declining weights.
            east = (end.longitude - start.longitude) * KM_PER_DEGREE * math.cos(math.radians(end.latitude))
            north = (end.latitude - start.latitude) * KM_PER_DEGREE
            velocity = (east / hours, north / hours)
            if math.hypot(*velocity) > MAX_SPEED_KMH:
                return None
            segments.append((velocity, 0.5 ** ((origin.observed - end.observed) / HORIZON / 3)))
    last = tuple(part / ((origin.observed - previous.observed) / HORIZON)
                 for part in displacement(previous, origin))
    total_weight = sum(weight for _, weight in segments)
    weighted = tuple(sum(velocity[axis] * weight for velocity, weight in segments) / total_weight for axis in (0, 1))
    return last, weighted


def project(origin: Point, velocity: tuple[float, float], hours: float) -> tuple[float, float]:
    east, north = velocity
    lat_km = KM_PER_DEGREE
    lon_km = lat_km * math.cos(math.radians(origin.latitude))
    return origin.latitude + hours * north / lat_km, origin.longitude + hours * east / lon_km


def distance(lat_lon: tuple[float, float], target: Point) -> float:
    lat, lon = lat_lon
    a, b = math.radians(lat), math.radians(target.latitude)
    lon_angle = math.radians(target.longitude - lon)
    h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(lon_angle / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(min(1, h)))


def paired_errors(track: Track):
    # Reuse the intended target horizon rather than giving the model its future target time.
    for i, origin in enumerate(track.points):
        issue = origin.available
        if issue - origin.observed > MAX_ISSUE_DELAY:
            continue
        velocities = known_velocity(track, i, issue)
        if velocities is None:
            continue
        nominal = origin.observed + HORIZON
        lo = bisect_left(track.times, nominal - TARGET_WINDOW)
        hi = bisect_right(track.times, nominal + TARGET_WINDOW)
        candidates = [point for point in track.points[lo:hi] if point.observed > issue]
        if not candidates:
            continue
        target = min(candidates, key=lambda point: (abs(point.observed - nominal), point.observed))
        hold = distance((origin.latitude, origin.longitude), target)
        last, incumbent = (distance(project(origin, velocity, 1.0), target) for velocity in velocities)
        yield origin.observed.astimezone(PACIFIC).date(), (hold, last, incumbent)


def day_bootstrap_lower(improvements: list[float]) -> float:
    rng = random.Random(581)
    draws = sorted(mean(rng.choices(improvements, k=len(improvements))) for _ in range(2000))
    return draws[99]


def score_group(tracks: list[Track]) -> dict:
    days = defaultdict(list)
    used_tracks = set()
    for track in tracks:
        for day, scores in paired_errors(track):
            days[day].append(scores)
            used_tracks.add((track.publisher, track.track_id))
    case_count = sum(map(len, days.values()))
    result = {"cases": case_count, "days": len(days), "tracks": len(used_tracks), "passed": False}
    if not case_count:
        return result
    daily = [tuple(map(mean, zip(*scores))) for _, scores in sorted(days.items())]
    hold, last, incumbent = map(mean, zip(*daily))
    result.update(hold_km=round(hold, 3), photo_motion_km=round(last, 3),
                  weighted_motion_km=round(incumbent, 3))
    if case_count < MIN_CASES or len(days) < MIN_DAYS or len(used_tracks) < MIN_TRACKS:
        return result
    hold_lower = day_bootstrap_lower([baseline - model for baseline, model, _ in daily])
    incumbent_lower = day_bootstrap_lower([baseline - model for _, model, baseline in daily])
    result["hold_improvement_lower_95_km"] = round(hold_lower, 3)
    result["weighted_improvement_lower_95_km"] = round(incumbent_lower, 3)
    result["passed"] = (
        hold - last >= max(MIN_GAIN_KM, hold * MIN_RELATIVE_GAIN) and hold_lower > 0
        and incumbent - last >= MIN_INCUMBENT_GAIN_KM and incumbent_lower > 0
    )
    return result


def by_group(sightings: list[dict], now: datetime) -> dict[str, list[Track]]:
    groups = defaultdict(list)
    for track in tracks_from(sightings, now):
        groups[track.group].append(track)
    return dict(groups)


def validated_photo_routes(sightings: list[dict], *, now: datetime) -> dict[str, dict]:
    results = {}
    for group, tracks in by_group(sightings, now).items():
        latest_time = max(track.times[-1] for track in tracks)
        latest = [track for track in tracks if track.times[-1] == latest_time]
        if len(latest) != 1 or now - latest_time > MAX_ISSUE_DELAY:
            continue
        track = latest[0]
        origin = track.points[-1]
        velocities = known_velocity(track, len(track.points) - 1, now)
        if velocities is None or not score_group(tracks)["passed"]:
            continue
        route = []
        for step in (0, 0.5, 1.0):
            lat, lon = project(origin, velocities[0], step)
            if not 47 <= lat <= 50.5 or not -126 <= lon <= -122:
                break
            route.append({"hours": step, "latitude": round(lat, 5), "longitude": round(lon, 5)})
        if len(route) == 3:
            results[group] = {
                "group": group,
                "generated_at": now.astimezone(timezone.utc).isoformat(),
                "generated_from": origin.original_time,
                "horizon_hours": 1,
                "model": "photo_id_linear_projection",
                "confidence": "low",
                "path": route,
            }
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="JSON object containing a sightings array")
    parser.add_argument("--as-of", type=timestamp, default=datetime.now(timezone.utc))
    args = parser.parse_args()
    payload = json.loads(args.input.read_text(encoding="utf-8"))
    sightings = [] if payload.get("demo") else payload["sightings"]
    groups = by_group(sightings, args.as_of)
    print(json.dumps({group: score_group(tracks) for group, tracks in groups.items()}, indent=2))


if __name__ == "__main__":
    main()
