const map = L.map('map', { scrollWheelZoom: false }).setView([48.42, -123.25], 8);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  maxZoom: 15, attribution: '&copy; OpenStreetMap contributors'
}).addTo(map);
const status = document.querySelector('#track-status');
document.querySelector('#method-button').addEventListener('click', () => {
  document.querySelector('#method-dialog').showModal();
});

const pacificTime = new Intl.DateTimeFormat(undefined, {
  month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit',
  timeZone: 'America/Los_Angeles', timeZoneName: 'short'
});

async function fetchSnapshot(name) {
  const cache = ['recent-reports', 'report-ridge-outlook'].includes(name) ? 'no-cache' : 'default';
  const response = await fetch(`./data/${name}.json`, {cache});
  if (!response.ok) throw new Error(`Could not load ${name}`);
  return response.json();
}

const reportsRequest = fetchSnapshot('recent-reports').catch(() => null);
const reportOutlookRequest = fetchSnapshot('report-ridge-outlook').catch(() => null);
let archiveLocation = null;
try {
  const [data, forecast] = await Promise.all(['sightings', 'forecast'].map(fetchSnapshot));
  const verified = data.sightings.filter(s => s.group && s.status === 'verified');
  const latest = verified.sort((a, b) => Date.parse(b.observed_at) - Date.parse(a.observed_at))[0];
  if (!latest) {
    status.textContent = 'Waiting for a verified pod sighting.';
  } else {
    const location = [latest.latitude, latest.longitude];
    const observed = pacificTime.format(new Date(latest.observed_at));
    document.querySelector('#pod-name').textContent = latest.group;
    document.querySelector('.live').textContent = data.demo ? 'Synthetic demo' : data.archive ? 'Research archive' : 'Salish Sea';
    document.querySelector('#last-observed').textContent = observed;
    if (latest.locality) {
      document.querySelector('#last-observed').append(` · ${latest.locality}`);
    }
    if (latest.source_url?.startsWith('https://www.whaleresearch.com/')) {
      const link = document.querySelector('#sighting-source');
      link.href = latest.source_url;
      link.hidden = false;
    } else if (latest.source) {
      document.querySelector('#last-observed').append(` · ${latest.source}`);
    }
    L.circleMarker(location, {radius: 8, color: '#fff', weight: 3, fillColor: '#000', fillOpacity: 1})
      .addTo(map).bindTooltip(data.demo ? 'Example observation' : data.archive ? 'Approximate encounter location' : 'Last known location');
    map.setView(location, 10);
    const age = Date.now() - Date.parse(latest.observed_at);
    const fresh = data.demo || (age >= 0 && age < 6 * 3600000);
    if (fresh && forecast?.path?.length && forecast.group === latest.group && forecast.generated_from === latest.observed_at) {
      const path = forecast.path.map(p => [p.latitude, p.longitude]);
      L.polyline(path, { color: '#000', weight: 7, opacity: .85 }).addTo(map);
      L.polyline(path, { color: '#fff', weight: 3, dashArray: '7 7' }).addTo(map);
      map.fitBounds([location, ...path], {padding: [36, 36], maxZoom: 10});
      status.textContent = data.demo ? 'Example six-hour path' : 'Six-hour estimated path';
      document.querySelector('#path-key').hidden = false;
    } else {
      status.textContent = data.archive
        ? 'Historical sighting · live forecast unavailable.'
        : 'Waiting for enough recent sightings of this pod.';
      if (data.archive) archiveLocation = location;
    }
  }
} catch {
  status.textContent = 'Track data is temporarily unavailable.';
}

const reportsStatus = document.querySelector('#reports-status');
const reportsToggle = document.querySelector('#reports-toggle');
const outlookToggle = document.querySelector('#report-outlook-toggle');
const outlookStatus = document.querySelector('#report-outlook-status');
const snapshot = await reportsRequest;
const snapshotTime = Date.parse(snapshot?.updated_at);
const validReports = Array.isArray(snapshot?.reports) && Number.isFinite(snapshotTime);
if (!validReports) {
  reportsToggle.checked = false;
  reportsStatus.textContent = 'Recent reports are temporarily unavailable.';
  outlookStatus.textContent = 'Estimate unavailable while reports are offline.';
} else {
  const reports = snapshot.reports.filter(report =>
    report &&
    Number.isFinite(report.latitude) && Math.abs(report.latitude) <= 90 &&
    Number.isFinite(report.longitude) && Math.abs(report.longitude) <= 180 &&
    Number.isFinite(Date.parse(report.reported_at))
  );
  const lastChecked = pacificTime.format(new Date(snapshotTime));
  const stale = Date.now() - snapshotTime > 24 * 60 * 60 * 1000;
  const freshness = stale ? `Snapshot may be stale. Last updated ${lastChecked}.` : `Updated ${lastChecked}.`;
  if (snapshot.source_url === 'https://salishsea.io/datasets/occurrences-v1') {
    document.querySelector('#reports-source').href = snapshot.source_url;
  }
  if (!reports.length) {
    reportsToggle.checked = false;
    reportsStatus.textContent = `No recent reports in the latest snapshot. ${freshness}`;
    outlookStatus.textContent = 'Waiting for recent reports.';
  } else {
    const pane = map.createPane('recentReports');
    pane.style.zIndex = '390';
    const icon = L.divIcon({
      className: 'report-marker',
      html: '<i class="report-symbol" aria-hidden="true"></i>',
      iconSize: [26, 26]
    });
    const layer = L.layerGroup();
    for (const report of reports) {
      const popup = document.createElement('div');
      popup.className = 'report-popup';
      const heading = document.createElement('strong');
      heading.textContent = 'Recent orca report';
      popup.append(heading);
      for (const text of [
        report.locality || 'Salish Sea',
        `Reported time: ${pacificTime.format(new Date(report.reported_at))}`,
        `Source: ${report.source || 'SalishSea.io'}`,
        'Approximate location · pod identity unverified'
      ]) {
        const paragraph = document.createElement('p');
        paragraph.textContent = text;
        popup.append(paragraph);
      }
      L.marker([report.latitude, report.longitude], {
        icon,
        pane: 'recentReports',
        title: 'Recent orca report'
      }).bindPopup(popup).addTo(layer);
    }
    reportsToggle.disabled = false;
    const outlookSnapshot = await reportOutlookRequest;
    const estimate = outlookSnapshot?.outlook;
    const basisTime = Date.parse(estimate?.basisAt);
    const endTime = Date.parse(estimate?.endAt);
    const validPoint = point => Array.isArray(point) && point.length === 2 &&
      point.every(Number.isFinite) && Math.abs(point[0]) <= 90 && Math.abs(point[1]) <= 180;
    const matchesReport = validPoint(estimate?.start) && reports.some(report =>
      Date.parse(report.reported_at) === basisTime && report.locality === estimate.locality &&
      report.latitude === estimate.start[0] && report.longitude === estimate.start[1]);
    const validEstimate = matchesReport && validPoint(estimate.end) &&
      endTime - basisTime === 30 * 60000 && basisTime <= Date.now() &&
      Date.now() - basisTime <= 24 * 60 * 60000 &&
      Number.isFinite(estimate.radiusMeters) && estimate.radiusMeters > 0 &&
      Number.isInteger(estimate.reportCount) && estimate.reportCount >= 3;
    const outlook = !stale && validEstimate ? estimate : null;
    const outlookLayer = L.layerGroup();
    if (outlook) {
      const outlookPane = map.createPane('reportOutlook');
      outlookPane.style.zIndex = '395';
      const shape = {pane: 'reportOutlook', interactive: false, color: '#12686e'};
      L.polyline([outlook.start, outlook.end], {
        ...shape, weight: 3, dashArray: '8 7'
      }).addTo(outlookLayer);
      L.circle(outlook.end, {
        ...shape, radius: outlook.radiusMeters, weight: 2, dashArray: '3 5',
        fillColor: '#12686e', fillOpacity: 0.12
      }).addTo(outlookLayer);
    }
    const setOutlookVisible = () => {
      outlookToggle.disabled = !reportsToggle.checked || !outlook;
      outlookLayer.remove();
      if (!reportsToggle.checked) {
        outlookStatus.textContent = 'Turn on recent reports to view the estimate.';
      } else if (!outlook) {
        if (stale) outlookStatus.textContent = 'Waiting for an updated reports snapshot.';
        else if (!outlookSnapshot) outlookStatus.textContent = 'The report model update is temporarily unavailable.';
        else if (estimate) outlookStatus.textContent = 'Waiting for a recent estimate that matches this reports snapshot.';
        else outlookStatus.textContent = 'Too few consistent recent reports for an estimate.';
      } else {
        if (outlookToggle.checked) outlookLayer.addTo(map);
        const label = Date.now() >= endTime ? 'Past 30-minute estimate' : '30-minute estimate';
        const visibility = outlookToggle.checked ? '' : ' · hidden';
        outlookStatus.textContent = `${label}${visibility} · ${outlook.locality} · ${outlook.reportCount} reports · ${pacificTime.format(new Date(basisTime))} to ${pacificTime.format(new Date(endTime))}.`;
      }
    };
    const setLayerVisible = () => {
      if (reportsToggle.checked) layer.addTo(map);
      else layer.remove();
      const count = `${reports.length} ${reports.length === 1 ? 'report' : 'reports'}`;
      reportsStatus.textContent = `${count} ${reportsToggle.checked ? 'shown' : 'hidden'}. ${freshness}`;
      setOutlookVisible();
    };
    reportsToggle.addEventListener('change', setLayerVisible);
    outlookToggle.addEventListener('change', setOutlookVisible);
    setLayerVisible();
    if (outlook) {
      const remaining = endTime - Date.now();
      if (remaining > 0) setTimeout(setOutlookVisible, remaining);
    }
    if (archiveLocation && reportsToggle.checked) {
      map.fitBounds([archiveLocation, ...reports.map(report => [report.latitude, report.longitude])], {
        padding: [32, 32],
        maxZoom: 10
      });
    }
  }
}
