#!/usr/bin/env node
import { readFileSync, writeFileSync } from 'node:fs';
import { parseArgs } from 'node:util';

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const RAD = Math.PI / 180;
const DAYS_PER_YEAR = 365.25;
const KM_PER_LAT = 111.2;
const KM_PER_LON = KM_PER_LAT * Math.cos(48 * RAD);
const CALIBRATION_START = Date.UTC(2025, 0, 1);
const HOLDOUT_START = Date.UTC(2026, 0, 1);
const HORIZONS = [1, 2, 3];
const COVERAGE = 0.8;
const SOURCE_URL = 'https://salishsea.io/datasets/occurrences-v1';
const LICENSE_URL = 'https://creativecommons.org/licenses/by/4.0/';
const LOCAL_DAY = new Intl.DateTimeFormat('en-CA', {timeZone: 'America/Los_Angeles',
  year: 'numeric', month: '2-digit', day: '2-digit'});

function point([north, east]) {
  return [north / KM_PER_LAT, east / KM_PER_LON];
}

function planarDistance(north, east, [otherNorth, otherEast]) {
  return Math.hypot(north - otherNorth, east - otherEast);
}

function distance([aLat, aLon], [bLat, bLon]) {
  const h = Math.sin((bLat - aLat) * RAD / 2) ** 2 +
    Math.cos(aLat * RAD) * Math.cos(bLat * RAD) * Math.sin((bLon - aLon) * RAD / 2) ** 2;
  return 2 * 6371.0088 * Math.asin(Math.sqrt(Math.min(1, h)));
}

function bearing([aLat, aLon], [bLat, bLon]) {
  const delta = (bLon - aLon) * RAD;
  const angle = Math.atan2(Math.sin(delta) * Math.cos(bLat * RAD),
    Math.cos(aLat * RAD) * Math.sin(bLat * RAD) - Math.sin(aLat * RAD) * Math.cos(bLat * RAD) * Math.cos(delta));
  return Math.round((angle / RAD + 360) % 360) % 360;
}

function normalize(input, now) {
  const reports = [];
  const seen = new Set();
  for (const row of input) {
    const {latitude, longitude, source, id, locality} = row;
    const time = Date.parse(row.reported_at);
    if (!id || !source || !Number.isFinite(time) || time > now ||
        !Number.isFinite(latitude) || latitude < 47 || latitude > 50.5 ||
        !Number.isFinite(longitude) || longitude < -126 || longitude > -122) continue;
    const key = JSON.stringify([source, time, latitude, longitude]);
    if (seen.has(key)) continue;
    seen.add(key);
    reports.push({time, id, source, locality, location: [latitude, longitude],
      coordinates: [latitude * KM_PER_LAT, longitude * KM_PER_LON]});
  }
  reports.sort((a, b) => a.time - b.time || a.id.localeCompare(b.id));

  // An archive timestamp that points to widely separated locations is ambiguous.
  const uniqueTimes = [];
  for (let i = 0; i < reports.length;) {
    const first = reports[i];
    let end = i + 1;
    while (reports[end]?.time === first.time) end++;
    const ambiguous = reports.slice(i + 1, end).some(row => distance(first.location, row.location) > 3);
    uniqueTimes.push({time: first.time, report: ambiguous ? null : first});
    i = end;
  }
  return uniqueTimes;
}

function firstNotBefore(rows, time) {
  let start = 0;
  let end = rows.length;
  while (start < end) {
    const mid = Math.floor((start + end) / 2);
    if (rows[mid].time < time) start = mid + 1;
    else end = mid;
  }
  return start;
}

function issueContext(reports, issue, lag) {
  const origin = reports[firstNotBefore(reports, issue - lag + 1) - 1]?.report;
  if (!origin || issue - origin.time >= DAY) return null;
  return {origin, issue, age: (issue - origin.time) / HOUR, season: (issue / DAY) % DAYS_PER_YEAR};
}

function seasonalGap(a, b) {
  const gap = Math.abs(a - b);
  return Math.min(gap, DAYS_PER_YEAR - gap);
}

function examplesAtHorizons(reports, now, lag) {
  const examples = new Map(HORIZONS.map(horizon => [horizon, []]));
  if (!reports.length) return examples;
  const interval = 6 * HOUR;
  const start = Math.ceil(reports[0].time / interval) * interval;
  for (let issue = start; issue < now; issue += interval) {
    const context = issueContext(reports, issue, lag);
    if (!context) continue;
    for (const horizon of HORIZONS) {
      const nominal = issue + horizon * DAY;
      // Wait for the entire scoring window to close, plus the assumed source delay.
      const availableAt = nominal + DAY / 2 + lag;
      if (availableAt > now) continue;
      const index = firstNotBefore(reports, nominal);
      const prior = reports[index - 1];
      const next = reports[index];
      const selected = next && (!prior || next.time - nominal < nominal - prior.time) ? next : prior;
      if (!selected?.report || Math.abs(selected.time - nominal) > DAY / 2) continue;
      examples.get(horizon).push({...context, target: selected.report, availableAt});
    }
  }
  return examples;
}

function fitCenter(training, context, seasonOnly = false) {
  const [north, east] = context.origin.coordinates;
  const analogs = [];
  let sum = 0;
  let squaredSum = 0;
  let fitNorth = 0;
  let fitEast = 0;
  for (const row of training) {
    if (row.availableAt >= context.issue) break;
    const season = seasonalGap(context.season, row.season) / 60;
    const location = seasonOnly ? 0 : planarDistance(north, east, row.origin.coordinates) / 55;
    const age = seasonOnly ? 0 : (context.age - row.age) / 15;
    const loss = season ** 2 + location ** 2 + age ** 2;
    if (loss > 11) continue;
    const weight = Math.exp(-loss / 2);
    const [targetNorth, targetEast] = row.target.coordinates;
    analogs.push([targetNorth, targetEast, weight]);
    sum += weight;
    squaredSum += weight ** 2;
    fitNorth += targetNorth * weight;
    fitEast += targetEast * weight;
  }

  const support = sum ** 2 / squaredSum;
  if (!sum || support < 40) return null;
  fitNorth /= sum;
  fitEast /= sum;
  // Robust center of historical outcomes, with a four-kilometer Huber floor.
  for (let iteration = 0; iteration < 4; iteration++) {
    let refinedNorth = 0;
    let refinedEast = 0;
    let total = 0;
    for (const [targetNorth, targetEast, weight] of analogs) {
      const robust = weight / Math.max(4, Math.hypot(fitNorth - targetNorth, fitEast - targetEast));
      refinedNorth += targetNorth * robust;
      refinedEast += targetEast * robust;
      total += robust;
    }
    fitNorth = refinedNorth / total;
    fitEast = refinedEast / total;
  }
  if (!seasonOnly) {
    fitNorth = 0.75 * fitNorth + 0.25 * north;
    fitEast = 0.75 * fitEast + 0.25 * east;
  }

  // Use an observed report location for the circle center.
  let bestDistance = Infinity;
  let best = null;
  for (const [targetNorth, targetEast, weight] of analogs) {
    if (weight < 0.03) continue;
    const error = Math.hypot(fitNorth - targetNorth, fitEast - targetEast);
    if (error >= bestDistance) continue;
    bestDistance = error;
    best = [targetNorth, targetEast];
  }
  return best ? {center: point(best).map(value => Number(value.toFixed(2)))} : null;
}

function calibrationRadius(residuals, issue) {
  const errors = residuals.filter(row => row.availableAt < issue && row.issue >= issue - 365 * DAY)
    .map(row => row.error).sort((a, b) => a - b);
  if (errors.length < 100) return null;
  const rank = Math.min(errors.length, Math.ceil((errors.length + 1) * COVERAGE));
  return Math.ceil(errors[rank - 1] / 5) * 5;
}

function average(values) {
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

function round(value) {
  return Number(value.toFixed(2));
}

function blockInterval(rows, comparison) {
  const byWeek = new Map();
  for (const row of rows) {
    const block = Math.floor(row.issue / (14 * DAY));
    if (!byWeek.has(block)) byWeek.set(block, []);
    byWeek.get(block).push(row[comparison] - row.error);
  }
  // Bootstrap intact fortnight blocks to keep repeated or neighboring reports together.
  const blocks = [...byWeek.values()].map(average);
  let seed = 153291;
  const draws = Array.from({length: 2000}, () => {
    let sum = 0;
    for (let i = 0; i < blocks.length; i++) {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      sum += blocks[Math.floor(seed / 4294967296 * blocks.length)];
    }
    return sum / blocks.length;
  }).sort((a, b) => a - b);
  return {blocks: blocks.length, mean_improvement_km: round(average(blocks)),
    lower_95pct_km: round(draws[50]), upper_95pct_km: round(draws[1949])};
}

function score(rows) {
  if (!rows.length) return {cases: 0, passes: false, directional_skill: false};
  const persistence = average(rows.map(row => row.persistence));
  const model = average(rows.map(row => row.error));
  const coverage = rows.filter(row => row.error <= row.radius).length / rows.length;
  const vsPersistence = blockInterval(rows, 'persistence');
  const vsSeason = blockInterval(rows, 'seasonal');
  const enough = rows.length >= 150 && vsPersistence.blocks >= 18;
  return {
    cases: rows.length,
    mean_error_km: {model: round(model), persistence: round(persistence), season_only: round(average(rows.map(row => row.seasonal)))},
    coverage_pct: round(coverage * 100),
    vs_persistence: vsPersistence,
    vs_season_only: vsSeason,
    passes: enough && model <= persistence * 0.95 && vsPersistence.lower_95pct_km > 0 && coverage >= 0.72,
    directional_skill: enough && vsSeason.lower_95pct_km > 0
  };
}

function replay(examples) {
  const residuals = [];
  const scored = [];
  for (const row of examples) {
    if (row.issue < CALIBRATION_START) continue;
    const candidate = fitCenter(examples, row);
    if (!candidate) continue;
    const error = distance(candidate.center, row.target.location);
    if (row.issue >= HOLDOUT_START) {
      const radius = calibrationRadius(residuals, row.issue);
      const seasonal = fitCenter(examples, row, true);
      if (radius && seasonal) scored.push({issue: row.issue, error, radius,
        persistence: distance(row.origin.location, row.target.location),
        seasonal: distance(seasonal.center, row.target.location)});
    }
    residuals.push({issue: row.issue, availableAt: row.availableAt, error});
  }
  return {residuals, summary: score(scored)};
}

function nextNearbyReport(rows, preceding, usedAreas) {
  const start = firstNotBefore(rows, preceding.time + HOUR / 2);
  for (let index = start; index < rows.length && rows[index].time <= preceding.time + 6 * HOUR; index++) {
    const candidate = rows[index].report;
    if (!candidate?.locality || candidate.source !== preceding.source || usedAreas.includes(candidate.locality)) continue;
    const distanceKm = distance(preceding.location, candidate.location);
    const hours = (candidate.time - preceding.time) / HOUR;
    if (distanceKm >= 4 && distanceKm <= 30 && distanceKm / hours <= 12) return candidate;
  }
  return null;
}

function recurringSequence(reports, context) {
  const anchor = context?.origin;
  if (!anchor?.locality) return null;
  // This groups recurrence in reports, which do not identify individual whales or pods.
  // Use archive history ending 30 days before issue, outside the recent map layer.
  const eligibleDays = new Set();
  const sequences = new Map();
  const historyEnd = firstNotBefore(reports, context.issue - 30 * DAY);
  const history = reports.slice(0, historyEnd);
  for (const {report: first} of history) {
    if (!first || first.source !== anchor.source || first.locality !== anchor.locality ||
        seasonalGap(context.season, (first.time / DAY) % DAYS_PER_YEAR) > 60 ||
        distance(anchor.location, first.location) > 15) continue;
    const day = LOCAL_DAY.format(first.time);
    eligibleDays.add(day);
    const second = nextNearbyReport(history, first, [first.locality]);
    if (!second) continue;
    const third = nextNearbyReport(history, second, [first.locality, second.locality]);
    if (!third) continue;
    const a = bearing(first.location, second.location);
    const b = bearing(second.location, third.location);
    const change = Math.abs(a - b);
    if (Math.min(change, 360 - change) > 60) continue;

    const sequence = [first, second, third];
    const key = JSON.stringify(sequence.map(row => row.locality));
    if (!sequences.has(key)) sequences.set(key, new Map());
    const dates = sequences.get(key);
    if (!dates.has(day)) dates.set(day, sequence);
  }

  const [best] = [...sequences.values()].sort((a, b) => b.size - a.size);
  if (!best || best.size < 10 || best.size / eligibleDays.size < 0.25) return null;
  const matches = [...best.values()];
  const years = [...new Set([...best.keys()].map(day => Number(day.slice(0, 4))))].sort();
  if (years.length < 3) return null;
  const centers = [0, 1, 2].map(index => [0, 1].map(axis =>
    average(matches.map(sequence => sequence[index].location[axis]))));
  // Keep a whole observed sequence instead of connecting separately averaged positions.
  const deviation = sequence => sequence.reduce((sum, row, index) => sum + distance(row.location, centers[index]), 0);
  const typical = matches.reduce((a, b) => deviation(a) <= deviation(b) ? a : b);
  return {
    path: typical.map(row => row.location),
    metadata: {areas: typical.map(row => row.locality), matched_days: best.size,
      eligible_days: eligibleDays.size, years}
  };
}

function generate(input, now) {
  const reports = normalize(input, now);
  const nominal = examplesAtHorizons(reports, now, HOUR);
  const late = examplesAtHorizons(reports, now, 6 * HOUR);
  const context = issueContext(reports, now, HOUR);
  const history = recurringSequence(reports, context);
  const diagnostics = [];
  const snapshot = {
    updated_at: new Date(now).toISOString(),
    source_url: SOURCE_URL,
    license_url: LICENSE_URL,
    model: 'seasonal report analogs',
    status: context ? 'insufficient_evidence' : 'stale',
    basis_at: context ? new Date(context.origin.time).toISOString() : null,
    expires_at: context ? new Date(context.origin.time + DAY).toISOString() : null,
    start: context?.origin.location ?? null,
    zones: [],
    path: [],
    historical_path: history?.path ?? [],
    historical_pattern: history?.metadata ?? null
  };

  const path = [];
  for (const horizon of HORIZONS) {
    const training = nominal.get(horizon);
    const test = replay(training);
    const sensitivity = replay(late.get(horizon));
    const passes = test.summary.passes && sensitivity.summary.passes;
    const directional = test.summary.directional_skill && sensitivity.summary.directional_skill;
    diagnostics.push({horizon_days: horizon, passes, directional_skill: directional,
      assumed_1h_source_delay: test.summary, assumed_6h_source_delay: sensitivity.summary});
    if (!context || !passes) continue;

    const estimate = fitCenter(training, context);
    const radius = calibrationRadius(test.residuals, now);
    if (!estimate || !radius) continue;
    const {center} = estimate;
    const start = context.origin.location;
    const shift = distance(start, center);
    snapshot.zones.push({horizon_days: horizon, center, radius_km: radius,
      coverage_pct: Math.round(COVERAGE * 100), observed_coverage_pct: test.summary.coverage_pct,
      bearing_degrees: shift >= 5 ? bearing(start, center) : null});
    if (directional && shift >= 5) path.push(center);
  }
  if (snapshot.zones.length) snapshot.status = 'active';
  // A route-like line requires multiple validated directional targets.
  if (path.length >= 2) snapshot.path = [snapshot.start, ...path];
  return {snapshot, diagnostics};
}

const {values: args} = parseArgs({options: {history: {type: 'string'}, output: {type: 'string'},
  asof: {type: 'string'}, backtest: {type: 'boolean'}}});
if (!args.history || (!args.output && !args.backtest)) {
  throw new Error('Use --history <normalized reports.json> with --output <snapshot.json> or --backtest');
}
const now = args.asof ? Date.parse(args.asof) : Date.now();
if (!Number.isFinite(now)) throw new Error('--asof requires an ISO timestamp');
const raw = JSON.parse(readFileSync(args.history, 'utf8'));
if (!Array.isArray(raw)) throw new Error('History must contain a normalized reports array');
const {snapshot, diagnostics} = generate(raw, now);
if (args.output) writeFileSync(args.output, JSON.stringify(snapshot, null, 2) + '\n');
if (args.backtest) console.log(JSON.stringify({holdout_start: new Date(HOLDOUT_START).toISOString(),
  issue_interval_hours: 6, target_tolerance_hours: 12, diagnostics}, null, 2));
