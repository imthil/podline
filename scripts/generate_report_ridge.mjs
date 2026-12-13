#!/usr/bin/env node
import { readFileSync, writeFileSync } from 'node:fs';
import { buildReportOutlook } from '../report-outlook.mjs';
import { ridgeEndpoint } from './report_ridge.mjs';

const reportsFile = new URL('../data/recent-reports.json', import.meta.url);
const modelFile = new URL('./report-ridge-model.json', import.meta.url);
const outputFile = process.argv[2] || new URL('../data/report-ridge-outlook.json', import.meta.url);
const snapshot = JSON.parse(readFileSync(reportsFile, 'utf8'));
const model = JSON.parse(readFileSync(modelFile, 'utf8'));
const now = Date.now();
const basis = buildReportOutlook(snapshot.reports, now);
let outlook = null;
if (basis) {
  outlook = {
    start: basis.start,
    end: ridgeEndpoint(basis, model),
    radiusMeters: basis.radiusMeters,
    locality: basis.locality,
    reportCount: basis.reportCount,
    basisAt: basis.basisAt,
    endAt: new Date(basis.time + 1800000).toISOString()
  };
}
writeFileSync(outputFile, JSON.stringify({outlook}, null, 2) + '\n');
console.log(outlook ? 'Wrote a separate 30-minute ridge estimate' : 'No qualifying sequence for the report-based estimate');
