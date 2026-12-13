const HOUR = 3600000;
const KM_PER_DEGREE = 111.32;

function motionBetween(start, end) {
  const hours = (end.time - start.time) / HOUR;
  if (hours < 0.25 || hours > 1.5) return null;

  const longitudeScale = KM_PER_DEGREE * Math.cos((start.latitude + end.latitude) * Math.PI / 360);
  const east = (end.longitude - start.longitude) * longitudeScale;
  const north = (end.latitude - start.latitude) * KM_PER_DEGREE;
  const distance = Math.hypot(east, north);
  const speed = distance / hours;
  if (distance < 1.5 || speed > 15) return null;
  return {east, north, speed, distance};
}

export function buildReportOutlook(reports, nowMs = Date.now()) {
  // Only compare nearby reports filed to the same collection and water area.
  // This heuristic cannot establish that the same whales appeared in each report.
  const groups = new Map();
  const seen = new Set();
  for (const report of reports) {
    const time = Date.parse(report.reported_at);
    const age = nowMs - time;
    if (!report.locality || !report.source || !report.id || seen.has(report.id) ||
        !Number.isFinite(age) || age < 0 || age > 24 * HOUR ||
        !Number.isFinite(report.latitude) || report.latitude < 47 || report.latitude > 50.5 ||
        !Number.isFinite(report.longitude) || report.longitude < -126 || report.longitude > -122) continue;
    seen.add(report.id);
    const key = JSON.stringify([report.source, report.locality]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push({...report, time});
  }

  let latest = null;
  for (const group of groups.values()) {
    group.sort((a, b) => a.time - b.time);
    for (let index = 2; index < group.length; index++) {
      const [first, middle, last] = group.slice(index - 2, index + 1);
      if (latest && latest.time >= last.time) continue;
      const a = motionBetween(first, middle);
      const b = motionBetween(middle, last);
      if (!a || !b) continue;
      const cosine = (a.east * b.east + a.north * b.north) / (a.distance * b.distance);
      if (cosine < Math.cos(75 * Math.PI / 180)) continue;

      const east = a.east + b.east;
      const north = a.north + b.north;
      const distance = Math.hypot(east, north);
      if (distance < 3) continue;
      const speed = Math.min(10, distance * HOUR / (last.time - first.time));
      const lonScale = KM_PER_DEGREE * Math.cos(last.latitude * Math.PI / 180);
      latest = {
        time: last.time,
        start: [last.latitude, last.longitude],
        end: [last.latitude + (north / distance * speed) / KM_PER_DEGREE,
          last.longitude + (east / distance * speed) / lonScale],
        radiusMeters: Math.max(4000, Math.abs(a.speed - b.speed) * 700 + 2500),
        pattern: [
          a.speed, b.speed, cosine,
          (a.north * b.east - a.east * b.north) / (a.distance * b.distance),
          (middle.time - first.time) / HOUR, (last.time - middle.time) / HOUR
        ],
        locality: last.locality,
        reportCount: 3,
        basisAt: new Date(last.time).toISOString(),
        endAt: new Date(last.time + HOUR).toISOString()
      };
    }
  }
  return latest;
}
