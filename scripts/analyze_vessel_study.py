#!/usr/bin/env python3
"""Compare short-horizon surfacing predictions in Houghton et al. (2015).

Input: the S2 Appendix XLSX (doi:10.1371/journal.pone.0140119.s002).
Output: aggregate benchmark metrics only.
"""

import argparse
from collections import defaultdict
from dataclasses import dataclass
import io
import json
import math
from statistics import mean, median
import sys
from xml.etree import ElementTree
from zipfile import ZipFile

NAMESPACES = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
SECONDS_PER_DAY = 86400


@dataclass(frozen=True)
class Observation:
    time: float
    latitude: float
    longitude: float
    kind: str
    vessel_class: str


@dataclass(frozen=True)
class Trial:
    day: int
    interval: str
    movement: tuple[float, float]
    traffic: tuple[float, float]
    target: tuple[float, float]
    ferry_seen: bool
    non_research_seen: bool


def intervals_from_xlsx(path):
    with ZipFile(path) as workbook:
        shared = ElementTree.fromstring(workbook.read("xl/sharedStrings.xml"))
        strings = ["".join(item.itertext()) for item in shared.findall("s:si", NAMESPACES)]
        sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
    intervals = defaultdict(list)
    rows = sheet.findall("s:sheetData/s:row", NAMESPACES)
    for row in rows[1:]:
        fields = {}
        for cell in row.findall("s:c", NAMESPACES):
            value = cell.findtext("s:v", namespaces=NAMESPACES)
            if value is not None and cell.get("t") == "s":
                value = strings[int(value)]
            fields[cell.attrib["r"].rstrip("0123456789")] = value
        try:
            observation = Observation(
                float(fields["I"]), float(fields["L"]), float(fields["M"]), fields["J"], fields["R"] or "",
            )
        except (KeyError, TypeError, ValueError):
            continue
        intervals[fields["K"]].append(observation)
    return intervals


def displacement(start, end):
    """Approximate local east/north displacement in kilometers."""
    return (
        (end.longitude - start.longitude) * 111.32 * math.cos(math.radians(start.latitude)),
        (end.latitude - start.latitude) * 111.32,
    )


def make_trials(intervals):
    for interval, observations in intervals.items():
        whales = sorted((obs for obs in observations if obs.kind == "Whale"), key=lambda obs: obs.time)
        vessels = [obs for obs in observations if obs.kind == "Vessel"]
        for previous, origin, target in zip(whales, whales[1:], whales[2:]):
            history = (origin.time - previous.time) * SECONDS_PER_DAY
            horizon = (target.time - origin.time) * SECONDS_PER_DAY
            if not (15 <= history <= 300 and 15 <= horizon <= 300):
                continue
            known = [v for v in vessels if 0 <= (origin.time - v.time) * SECONDS_PER_DAY <= 300]
            if not known:
                continue
            nearby = []
            for vessel in known:
                if not vessel.vessel_class or vessel.vessel_class == "Research":
                    continue
                offset = displacement(vessel, origin)
                distance = math.hypot(*offset)
                if 0 < distance <= 1:
                    nearby.append((distance, offset, vessel.vessel_class))
            traffic = (0.0, 0.0)
            if nearby:
                distance, offset, _ = min(nearby)
                # A signed coefficient learns attraction or avoidance.
                traffic = tuple(component / distance * horizon / 3600 for component in offset)
            yield Trial(
                day=int(origin.time), interval=interval,
                movement=tuple(delta * horizon / history for delta in displacement(previous, origin)),
                traffic=traffic, target=displacement(origin, target),
                ferry_seen=any(kind == "Ferry" for _, _, kind in nearby),
                non_research_seen=bool(nearby),
            )


def dot(a, b):
    return math.fsum(x * y for x, y in zip(a, b))


def fit(trials):
    movement_squares = sum(dot(t.movement, t.movement) for t in trials)
    movement_target = sum(dot(t.movement, t.target) for t in trials)
    no_traffic_scale = movement_target / movement_squares if movement_squares else 0.0
    traffic_squares = sum(dot(t.traffic, t.traffic) for t in trials)
    cross = sum(dot(t.movement, t.traffic) for t in trials)
    traffic_target = sum(dot(t.traffic, t.target) for t in trials)
    determinant = movement_squares * traffic_squares - cross * cross
    if determinant <= 1e-12:
        return no_traffic_scale, no_traffic_scale, 0.0
    return (
        no_traffic_scale,
        (movement_target * traffic_squares - cross * traffic_target) / determinant,
        (movement_squares * traffic_target - cross * movement_target) / determinant,
    )


def errors_for(test, coefficients):
    baseline, motion, traffic = coefficients
    for trial in test:
        yield {
            "persistence": math.hypot(*trial.target),
            "movement": math.dist(trial.target, tuple(baseline * x for x in trial.movement)),
            "movement_and_nearby_vessel": math.dist(
                trial.target, tuple(motion * x + traffic * v for x, v in zip(trial.movement, trial.traffic)),
            ),
        }


def summarize(errors):
    return {
        model: {
            "mean_error_m": round(1000 * mean(row[model] for row in errors), 1),
            "median_error_m": round(1000 * median(row[model] for row in errors), 1),
        }
        for model in errors[0]
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", help="Path to the Houghton et al. S2 Appendix XLSX, or - for stdin")
    args = parser.parse_args()
    workbook = io.BytesIO(sys.stdin.buffer.read()) if args.workbook == "-" else args.workbook
    intervals = intervals_from_xlsx(workbook)
    trials = list(make_trials(intervals))
    days = sorted({trial.day for trial in trials})
    if len(days) < 4:
        parser.error("Need at least four eligible study days")
    errors = []
    improvements = 0
    for day in days:
        train = [t for t in trials if t.day != day]
        test = [t for t in trials if t.day == day]
        day_errors = list(errors_for(test, fit(train)))
        errors.extend(day_errors)
        improvements += mean(r["movement_and_nearby_vessel"] - r["movement"] for r in day_errors) < 0
    past = [t for t in trials if t.day < days[-3]]
    future = [t for t in trials if t.day >= days[-3]]
    print(json.dumps({
        "forecast_window_seconds": [15, 300],
        "trial_count": len(trials),
        "interval_count": len({trial.interval for trial in trials}),
        "day_count": len(days),
        "nearby_non_research_vessel_trials": sum(trial.non_research_seen for trial in trials),
        "nearby_ferry_trials": sum(trial.ferry_seen for trial in trials),
        "leave_one_day_out": summarize(errors),
        "days_with_lower_mean_error_from_vessel_feature": improvements,
        "last_three_days_trial_count": len(future),
        "last_three_days_holdout": summarize(list(errors_for(future, fit(past)))),
    }, indent=2))


if __name__ == "__main__":
    main()
