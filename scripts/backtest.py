#!/usr/bin/env python3
"""Score the next same-pod sighting with a chronological holdout at every origin.

Input is a JSON object with a sightings array and optional demo flag. Verified
rows need group, source, observed_at (ISO 8601 with timezone) and either
latitude/longitude in degrees or x_km/y_km in a local metric projection.
Optional track_id prevents links between sessions. Optional available_at is
when a sighting could have been used. Its absence assumes immediate access.
Set publication time only if the test represents that publishing workflow.

Optional conditions are matched at the origin, using numeric values in objects
with observed_at, available_at and source. Names and units:
temperature_c (°C), current_east_ms and current_north_ms (m/s), prey_index
(one consistent series and scale), ferry_density (one consistent measure).
Optional ferry_route_distance_km (km) is scored separately as a route proxy.
Use only source measurements that describe the origin location and whose
timestamps are at or before the forecast issue time. Missing features remain
missing. The benchmark scores endpoints at sighting times and cannot validate
the intervening path.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


FEATURES = {
    "temperature": ("temperature_c",),
    "currents": ("current_east_ms", "current_north_ms"),
    "prey": ("prey_index",),
    "ferry": ("ferry_density",),
}
FEATURES["all"] = tuple(key for keys in FEATURES.values() for key in keys)
FEATURES["ferry_route_proxy"] = ("ferry_route_distance_km",)
CONDITION_KEYS = (*FEATURES["all"], *FEATURES["ferry_route_proxy"])
MIN_HOURS = 0.25
MAX_HOURS = 6.0
MAX_TRAIN = 250


def utc(value: str) -> datetime:
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if date.tzinfo is None:
        raise ValueError("timestamps require explicit timezone offsets")
    return date.astimezone(timezone.utc)


def numeric(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("measurements and coordinates require finite numbers")
    return float(value)


@dataclass
class Sighting:
    group: str
    track_id: str
    observed: datetime
    available: datetime
    point: tuple[float, float]
    geographic: bool
    conditions: dict


@dataclass
class Case:
    origin: Sighting
    target: Sighting
    hours: float
    velocity: tuple[float, float] | None
    observed_velocity: tuple[float, float]
    features: dict[str, float]


def interval_hours(first: Sighting, second: Sighting) -> float:
    return (second.observed - first.observed).total_seconds() / 3600


def delta_km(origin: Sighting, target: Sighting) -> tuple[float, float]:
    east, north = (b - a for a, b in zip(origin.point, target.point))
    if origin.geographic:
        east = ((east + 180) % 360 - 180) * 111.32 * math.cos(math.radians(target.point[1]))
        north *= 111.32
    return east, north


def endpoint_error(case: Case, correction: tuple[float, float] = (0, 0), *, motion: bool = False) -> float:
    baseline = case.velocity if motion else (0, 0)
    assert baseline is not None
    east, north = ((v + c) * case.hours for v, c in zip(baseline, correction))
    origin, target = case.origin, case.target
    if not origin.geographic:
        return math.hypot(origin.point[0] + east - target.point[0], origin.point[1] + north - target.point[1])
    lon, lat = origin.point
    predicted_lon = lon + east / (111.32 * math.cos(math.radians(lat)))
    predicted_lat = max(-90, min(90, lat + north / 111.32))
    target_lon, target_lat = target.point
    a, b = map(math.radians, (predicted_lat, target_lat))
    dx = math.radians(target_lon - predicted_lon)
    h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(dx / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(min(1, max(0, h))))


def velocity_at(track: list[Sighting], index: int, issue: datetime) -> tuple[float, float] | None:
    origin = track[index]
    first = index
    while first > 0 and interval_hours(track[first - 1], origin) <= 12:
        first -= 1
    known = [row for row in track[first:index + 1] if row.available <= issue]
    if len(known) < 2 or not MIN_HOURS <= interval_hours(known[-2], origin) <= MAX_HOURS:
        return None
    segments = []
    for start, end in zip(known, known[1:]):
        hours = interval_hours(start, end)
        if MIN_HOURS <= hours <= MAX_HOURS:
            east, north = delta_km(start, end)
            weight = .5 ** (interval_hours(end, origin) / 3)
            segments.append((east / hours, north / hours, weight))
    weight_sum = sum(weight for _, _, weight in segments)
    return (
        sum(east * weight for east, _, weight in segments) / weight_sum,
        sum(north * weight for _, north, weight in segments) / weight_sum,
    )


def collect_cases(payload: dict, counters: Counter, horizon: float) -> list[Case]:
    tracks = defaultdict(list)
    seen = defaultdict(list)
    if payload.get("demo"):
        counters["synthetic_rows_excluded"] = len(payload["sightings"])
        return []
    for row in payload["sightings"]:
        if not isinstance(row, dict):
            counters["invalid_sighting_rows"] += 1
            continue
        if row.get("status") != "verified" or row.get("demo") or not row.get("group") or not row.get("source"):
            counters["unverified_or_unsourced_rows"] += 1
            continue
        try:
            observed = utc(row["observed_at"])
            available = utc(row["available_at"]) if row.get("available_at") else observed
            if available < observed:
                raise ValueError("sighting was available before its observation")
            geographic = "latitude" in row or "longitude" in row
            if geographic:
                point = numeric(row["longitude"]), numeric(row["latitude"])
                if abs(point[0]) > 180 or abs(point[1]) >= 90:
                    raise ValueError("coordinates out of range")
            else:
                point = numeric(row["x_km"]), numeric(row["y_km"])
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            counters["invalid_sighting_rows"] += 1
            continue
        counters["accepted_verified_rows"] += 1
        if not row.get("available_at"):
            counters["assumed_sighting_availability_rows"] += 1
        conditions = row.get("conditions")
        sighting = Sighting(str(row["group"]), str(row.get("track_id") or ""), observed, available, point,
                            geographic, conditions if isinstance(conditions, dict) else {})
        seen[(sighting.group, sighting.track_id, geographic, observed)].append(sighting)
    for (group, track_id, geographic, _), rows in seen.items():
        if len({row.point for row in rows}) > 1:
            counters["conflicting_simultaneous_rows"] += len(rows)
            continue
        counters["duplicate_sighting_rows"] += len(rows) - 1
        tracks[(group, track_id, geographic)].append(min(rows, key=lambda row: row.available))

    cases = []
    for track in tracks.values():
        track.sort(key=lambda row: row.observed)
        for index, (origin, target) in enumerate(zip(track, track[1:])):
            hours = interval_hours(origin, target)
            issue = origin.available
            if not MIN_HOURS <= hours <= horizon or target.observed <= issue:
                counters["pairs_outside_horizon_or_known_before_issue"] += 1
                continue
            velocity = velocity_at(track, index, issue)
            if velocity is None:
                counters["pairs_without_recent_baseline_history"] += 1
            raw_delta = delta_km(origin, target)
            features = {}
            for key in CONDITION_KEYS:
                sample = origin.conditions.get(key)
                if sample is None:
                    continue
                try:
                    measured = utc(sample["observed_at"])
                    available = utc(sample["available_at"])
                    if not sample["source"] or not measured <= available <= issue:
                        counters[f"{key}_unavailable_at_issue"] += 1
                        continue
                    features[key] = numeric(sample["value"])
                except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                    counters[f"{key}_invalid_samples"] += 1
            observed_velocity = tuple(d / hours for d in raw_delta)
            cases.append(Case(origin, target, hours, velocity, observed_velocity, features))
    return sorted(cases, key=lambda case: case.origin.available)


def solve(matrix: list[list[float]], result: list[float]) -> list[float]:
    """Pivoted elimination for the small, positively regularized normal system."""
    augmented = [row[:] + [target] for row, target in zip(matrix, result)]
    for column in range(len(result)):
        pivot = max(range(column, len(result)), key=lambda row: abs(augmented[row][column]))
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        augmented[column] = [value / divisor for value in augmented[column]]
        for row in range(len(result)):
            if row == column:
                continue
            factor = augmented[row][column]
            augmented[row] = [a - factor * b for a, b in zip(augmented[row], augmented[column])]
    return [row[-1] for row in augmented]


def fit_correction(
    train: list[Case], case: Case, keys: tuple[str, ...], *, motion: bool,
) -> tuple[tuple[float, ...], tuple[float, ...]]:
    means = [statistics.mean(row.features[key] for row in train) for key in keys]
    scales = [statistics.pstdev(row.features[key] for row in train) or 1 for key in keys]
    rows = [[(row.features[key] - mean) / scale for key, mean, scale in zip(keys, means, scales)] for row in train]
    columns = list(zip(*rows))
    matrix = [[sum(a * b for a, b in zip(left, right)) for right in columns] for left in columns]
    for i in range(len(keys)):
        matrix[i][i] += 1.0
    values = [(case.features[key] - mean) / scale for key, mean, scale in zip(keys, means, scales)]
    calibrate = []
    predict = []
    outcomes_by_row = []
    for row in train:
        baseline = row.velocity if motion else (0, 0)
        assert baseline is not None
        outcomes_by_row.append(tuple(observed - v for observed, v in zip(row.observed_velocity, baseline)))
    for outcomes in zip(*outcomes_by_row):
        mean = statistics.mean(outcomes)
        rhs = [sum(x * (y - mean) for x, y in zip(column, outcomes)) for column in columns]
        coefficients = solve(matrix, rhs)
        calibrate.append(mean)
        predict.append(mean + sum(x * beta for x, beta in zip(values, coefficients)))
    return tuple(calibrate), tuple(predict)


def accuracy(errors: list[float]) -> dict:
    return {
        "mean_km": round(statistics.mean(errors), 3),
        "median_km": round(statistics.median(errors), 3),
    }


def evaluate_signal(cases: list[Case], keys: tuple[str, ...], min_train: int, min_test: int, *, motion: bool) -> dict:
    grouped = defaultdict(list)
    matched = [case for case in cases if all(key in case.features for key in keys)]
    for case in matched:
        grouped[(case.origin.group, case.origin.geographic)].append(case)
    history = {}
    for key, rows in grouped.items():
        rows.sort(key=lambda row: row.target.available)
        history[key] = [row.target.available for row in rows], rows

    errors = defaultdict(list)
    evaluated_by_pod = Counter()
    for case in matched:
        completed, rows = history[(case.origin.group, case.origin.geographic)]
        end = bisect_left(completed, case.origin.available)
        train = rows[max(0, end - MAX_TRAIN):end]
        if len(train) < min_train:
            continue
        calibrated, environmental = fit_correction(train, case, keys, motion=motion)
        baseline_name = "movement_baseline" if motion else "persistence_baseline"
        errors[baseline_name].append(endpoint_error(case, motion=motion))
        errors["calibrated_baseline"].append(endpoint_error(case, calibrated, motion=motion))
        errors["environmental_model"].append(endpoint_error(case, environmental, motion=motion))
        evaluated_by_pod[case.origin.group] += 1
    evaluated = len(errors["environmental_model"])
    result = {
        "status": "scored" if evaluated >= min_test else "insufficient_overlap",
        "matched_cases": len(matched),
        "evaluated_cases": evaluated,
        "evaluated_by_pod": dict(sorted(evaluated_by_pod.items())),
        "missing_by_feature": {key: sum(key not in case.features for case in cases) for key in keys},
    }
    if evaluated >= min_test:
        result["scores"] = {name: accuracy(values) for name, values in errors.items()}
        result["mean_improvement_vs_calibrated_km"] = round(
            statistics.mean(errors["calibrated_baseline"]) - statistics.mean(errors["environmental_model"]), 3,
        )
    return result


def benchmark(payload: dict, *, horizon: float = MAX_HOURS, min_train: int = 30, min_test: int = 20) -> dict:
    counters = Counter()
    cases = collect_cases(payload, counters, horizon)
    motion_cases = [case for case in cases if case.velocity is not None]
    return {
        "evaluation": "next observed endpoint; rolling chronological holdout",
        "max_horizon_hours": horizon,
        "min_prior_matched_cases_per_pod": min_train,
        "min_evaluated_cases": min_test,
        "counts": dict(counters),
        "projected_only_cases": sum(not case.origin.geographic for case in cases),
        "persistence_baseline": {
            "cases": len(cases),
            "status": "scored" if len(cases) >= min_test else "insufficient_sightings",
            "scores": accuracy([endpoint_error(case) for case in cases]) if len(cases) >= min_test else None,
        },
        "movement_baseline": {
            "cases": len(motion_cases),
            "status": "scored" if len(motion_cases) >= min_test else "insufficient_sightings",
            "scores": accuracy([endpoint_error(case, motion=True) for case in motion_cases])
            if len(motion_cases) >= min_test else None,
        },
        "signals_over_movement": {
            key: evaluate_signal(motion_cases, features, min_train, min_test, motion=True) for key, features in FEATURES.items()
        },
        "signals_over_persistence": {
            key: evaluate_signal(cases, features, min_train, min_test, motion=False) for key, features in FEATURES.items()
        },
    }


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("input", type=Path)
    cli.add_argument("--horizon", type=float, default=MAX_HOURS, help="maximum observation gap in hours")
    cli.add_argument("--min-train", type=int, default=30, help="minimum known training pairs for the same pod")
    cli.add_argument("--min-test", type=int, default=20, help="minimum held-out pairs before reporting scores")
    args = cli.parse_args()
    if not MIN_HOURS <= args.horizon <= MAX_HOURS or not 2 <= args.min_train <= MAX_TRAIN or args.min_test < 1:
        cli.error("horizon must be 0.25 to 6 hours, min-train 2 to 250, and min-test positive")
    try:
        payload = json.loads(args.input.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("sightings"), list):
            raise ValueError("input needs a sightings array")
        print(json.dumps(benchmark(payload, horizon=args.horizon, min_train=args.min_train, min_test=args.min_test), indent=2))
    except (OSError, ValueError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
