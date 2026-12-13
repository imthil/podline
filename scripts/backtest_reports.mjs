#!/usr/bin/env node
// Read a JSON array of normalized SalishSea.io reports from stdin.
// Example, from the repository root:
// python3 -B -c 'import json,sys; from datetime import datetime,timezone; from scripts.refresh_recent_reports import archive_reports; print(json.dumps(archive_reports(sys.argv[1],datetime.now(timezone.utc),window=None)))' /path/to/archive.zip | node scripts/backtest_reports.mjs
import { readFileSync } from 'node:fs';
import { buildReportOutlook } from '../report-outlook.mjs';
import { fitRidge, ridgeEndpoint } from './report_ridge.mjs';

const MINUTE = 60000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;
const rad = Math.PI / 180;

function distance([aLat, aLon], [bLat, bLon]) {
  const h = Math.sin((bLat - aLat) * rad / 2) ** 2 +
    Math.cos(aLat * rad) * Math.cos(bLat * rad) * Math.sin((bLon - aLon) * rad / 2) ** 2;
  return 2 * 6371.0088 * Math.asin(Math.sqrt(Math.min(1, h)));
}

function compare(outlook, target, fixedMinutes) {
  const fraction = fixedMinutes === undefined ? (target.time - outlook.time) / HOUR : fixedMinutes / 60;
  const predicted = outlook.start.map((value, i) => value + fraction * (outlook.end[i] - value));
  const observed = [target.latitude, target.longitude];
  return {
    day: outlook.basisAt.slice(0, 10),
    elapsed: (target.time - outlook.time) / MINUTE,
    outlook: distance(predicted, observed),
    persistence: distance(outlook.start, observed)
  };
}

function summary(rows) {
  if (!rows.length) return {cases: 0};
  const n = rows.length;
  const mean = values => values.reduce((sum, x) => sum + x, 0) / values.length;
  const median = values => {
    values.sort((a, b) => a - b);
    return (values[Math.floor((n - 1) / 2)] + values[Math.floor(n / 2)]) / 2;
  };
  const rounded = x => Number(x.toFixed(3));
  const deltas = rows.map(x => x.persistence - x.outlook);
  const byDay = new Map();
  for (const [i, row] of rows.entries()) {
    if (!byDay.has(row.day)) byDay.set(row.day, []);
    byDay.get(row.day).push(deltas[i]);
  }
  const daily = [...byDay.values()].map(mean);
  // Sample complete days so multiple reports in the same day stay together.
  let seed = 123456789;
  const resampled = Array.from({length: 2000}, () => {
    let total = 0;
    for (let i = 0; i < daily.length; i++) {
      seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
      total += daily[Math.floor(seed / 4294967296 * daily.length)];
    }
    return total / daily.length;
  }).sort((a, b) => a - b);
  return {
    cases: n,
    days: byDay.size,
    median_lead_minutes: rounded(median(rows.map(x => x.elapsed))),
    mean_km: {persistence: rounded(mean(rows.map(x => x.persistence))), outlook: rounded(mean(rows.map(x => x.outlook)))},
    median_km: {persistence: rounded(median(rows.map(x => x.persistence))), outlook: rounded(median(rows.map(x => x.outlook)))},
    outlook_wins: deltas.filter(x => x > 1e-6).length,
    ties: deltas.filter(x => Math.abs(x) <= 1e-6).length,
    mean_improvement_km: rounded(mean(deltas)),
    equal_day_weight_mean_improvement_km: rounded(mean(daily)),
    equal_day_weight_bootstrap_95pct_km: [rounded(resampled[50]), rounded(resampled[1949])]
  };
}

function replay(reports, availabilityLag) {
  const matches = { nextSameArea: [], hourSameArea: [], nextAnyArea: [] };
  let candidateOrigins = 0;
  let outlookOrigins = 0;
  let ambiguousOrigins = 0;
  let nextEligibleOrigins = 0;
  for (let first = 0; first < reports.length;) {
    const originTime = reports[first].time;
    let after = first + 1;
    while (reports[after]?.time === originTime) after++;
    const anchors = reports.slice(first, after);
    const issueTime = originTime + availabilityLag;
    const future = [];
    for (let i = after; i < reports.length && reports[i].time <= originTime + 75 * MINUTE; i++) {
      if (reports[i].time > issueTime) future.push(reports[i]);
    }
    const hasNext = anchors.some(origin => future.some(r => r.time <= originTime + HOUR &&
      r.locality === origin.locality && r.source === origin.source));
    if (hasNext) nextEligibleOrigins++;
    candidateOrigins++;

    const recent = reports.slice(Math.max(0, after - 50), after).reverse().filter(r => issueTime - r.time <= 7 * DAY);
    const outlook = buildReportOutlook(recent, issueTime);
    first = after;
    if (!outlook || outlook.time !== originTime) continue;
    const origins = anchors.filter(r => r.locality === outlook.locality &&
      r.latitude === outlook.start[0] && r.longitude === outlook.start[1]);
    if (origins.length !== 1) {
      ambiguousOrigins++;
      continue;
    }
    outlookOrigins++;
    const origin = origins[0];
    const sameSource = future.filter(r => r.source === origin.source);
    const sameArea = sameSource.filter(r => r.locality === origin.locality);
    // A target must be unique at the selected timestamp; there is no known
    // match when an archive has two different locations for that moment.
    function add(key, candidates, fixedHour) {
      const target = candidates[0];
      if (!target || candidates.some(r => r !== target && r.time === target.time)) return;
      matches[key].push(compare(outlook, target, fixedHour ? 60 : undefined));
    }
    add('nextSameArea', sameArea.filter(r => r.time <= originTime + HOUR), false);
    add('nextAnyArea', sameSource.filter(r => r.time <= originTime + HOUR), false);
    add('hourSameArea', sameArea.filter(r => r.time >= originTime + 45 * MINUTE)
      .sort((a, b) => Math.abs(a.time - originTime - HOUR) - Math.abs(b.time - originTime - HOUR) || a.time - b.time), true);
  }
  return {
    assumed_availability_lag_minutes: availabilityLag / MINUTE,
    candidate_origin_times: candidateOrigins,
    origin_times_with_a_later_same_area_report_inside_one_hour: nextEligibleOrigins,
    new_unambiguous_outlook_times: outlookOrigins,
    ambiguous_outlook_times_excluded: ambiguousOrigins,
    next_same_collection_and_area_inside_one_hour: summary(matches.nextSameArea),
    one_hour_endpoint_same_collection_and_area_within_15_minutes: summary(matches.hourSameArea),
    next_same_collection_any_area_inside_one_hour: summary(matches.nextAnyArea)
  };
}

function halfHourCases(reports, lagMinutes, scheduleMinutes = 0) {
  const forecastMinutes = 30;
  const interval = scheduleMinutes * MINUTE;
  const offset = 17 * MINUTE; // GitHub Actions cron: 17 */6 * * *
  const samples = [];
  let forecasts = 0;
  let visibleEnd = 0;
  for (let first = 0; first < reports.length;) {
    const time = reports[first].time;
    let after = first + 1;
    while (reports[after]?.time === time) after++;
    const anchors = reports.slice(first, after);
    first = after;
    const earliestIssue = time + lagMinutes * MINUTE;
    const issue = interval ? Math.ceil((earliestIssue - offset) / interval) * interval + offset : earliestIssue;
    if (issue >= time + forecastMinutes * MINUTE) continue;

    const latestAvailableEvent = issue - lagMinutes * MINUTE;
    visibleEnd = Math.max(visibleEnd, after);
    while (reports[visibleEnd]?.time <= latestAvailableEvent) visibleEnd++;
    const recent = reports.slice(Math.max(0, visibleEnd - 50), visibleEnd).reverse()
      .filter(r => issue - r.time <= 7 * DAY);
    const outlook = buildReportOutlook(recent, issue);
    if (!outlook || outlook.time !== time) continue;
    const origin = anchors.filter(r => r.locality === outlook.locality &&
      r.latitude === outlook.start[0] && r.longitude === outlook.start[1]);
    if (origin.length !== 1) continue;
    forecasts++;

    const candidates = [];
    for (let i = after; i < reports.length && reports[i].time <= time + 35 * MINUTE; i++) {
      const r = reports[i];
      if (r.time >= time + 25 * MINUTE && r.time > issue &&
          r.locality === origin[0].locality && r.source === origin[0].source) candidates.push(r);
    }
    candidates.sort((a, b) => Math.abs(a.time - time - forecastMinutes * MINUTE) -
      Math.abs(b.time - time - forecastMinutes * MINUTE) || a.time - b.time);
    const target = candidates[0];
    if (!target || candidates.slice(1).some(r => r.time === target.time)) continue;
    samples.push({outlook, target});
  }
  return {samples, forecasts};
}

function replayHalfHour(reports, lagMinutes, scheduleHours = 0) {
  const {samples: cases, forecasts} = halfHourCases(reports, lagMinutes, scheduleHours * 60);
  const samples = cases.map(({outlook, target}) => compare(outlook, target, 30));
  return {
    assumed_availability_lag_minutes: lagMinutes,
    scheduled_interval_hours: scheduleHours || null,
    new_unambiguous_outlooks: forecasts,
    all_dates: summary(samples),
    year_2026: summary(samples.filter(x => x.day.startsWith('2026-')))
  };
}

function trainRidge(reports) {
  const cutoff = Date.parse('2026-01-01T00:00:00Z');
  const earlier = halfHourCases(reports, 15).samples.filter(row => row.target.time < cutoff);
  if (!earlier.length) throw new Error('No eligible training examples before 2026');
  return {cutoff, trainingExamples: earlier.length, model: fitRidge(earlier)};
}

function backtestRidge(reports) {
  const {cutoff, trainingExamples, model} = trainRidge(reports);
  function score(scheduleMinutes) {
    const matches = halfHourCases(reports, 15, scheduleMinutes).samples
      .filter(row => row.outlook.time >= cutoff);
    const scored = matches.map(({outlook, target}) => {
      const row = compare(outlook, target, 30);
      row.outlook = distance(ridgeEndpoint(outlook, model), [target.latitude, target.longitude]);
      return row;
    });
    return {
      refresh_interval_minutes: scheduleMinutes || null,
      ridge: summary(scored),
      extrapolation: summary(matches.map(({outlook, target}) => compare(outlook, target, 30)))
    };
  }
  return {
    ridge_penalty: 10,
    training_examples: trainingExamples,
    holdout_start: '2026-01-01',
    assumed_source_delay_minutes: 15,
    target_window_minutes: [25, 35],
    holdout: [score(0), score(360), score(15)]
  };
}

const raw = JSON.parse(readFileSync(0, 'utf8'));
const seen = new Set();
const reports = [];
for (const row of raw) {
  const time = Date.parse(row.reported_at);
  if (!Number.isFinite(time)) continue;
  const key = JSON.stringify([row.source, row.locality, time, row.latitude, row.longitude]);
  if (seen.has(key)) continue;
  seen.add(key);
  reports.push({...row, time});
}
reports.sort((a, b) => a.time - b.time || a.id.localeCompare(b.id));
if (process.argv.includes('--export-ridge')) {
  const {cutoff, trainingExamples, model} = trainRidge(reports);
  console.log(JSON.stringify({trained_before: new Date(cutoff).toISOString(), training_examples: trainingExamples, ...model}, null, 2));
} else {
  const results = {
    input_reports: raw.length,
    deduplicated_reports: reports.length,
    first_report: reports[0]?.reported_at,
    last_report: reports.at(-1)?.reported_at
  };
  if (process.argv.includes('--ridge')) {
    results.ridge_backtest = backtestRidge(reports);
  } else if (process.argv.includes('--half-hour')) {
    results.target_window_minutes_after_last_report = [25, 35];
    results.half_hour_replays = [replayHalfHour(reports, 0), replayHalfHour(reports, 15), replayHalfHour(reports, 15, 6)];
  } else {
    results.replays = [replay(reports, 0), replay(reports, 30 * MINUTE)];
  }
  console.log(JSON.stringify(results, null, 2));
}
