const byId = id => document.getElementById(id);
const day = 24 * 60 * 60 * 1000;
const minute = 60 * 1000;
const pacificDate = new Intl.DateTimeFormat('en-US', {
  month: 'short', day: 'numeric', year: 'numeric', timeZone: 'America/Los_Angeles'
});
const pacificTime = new Intl.DateTimeFormat('en-US', {
  month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
  timeZone: 'America/Los_Angeles', timeZoneName: 'short'
});
const region = { center: [48.30, -123.08], zoom: 8 };
const compact = window.matchMedia('(max-width: 640px)');
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

const layersControl = byId('map-layers');
const guide = byId('method-dialog');
byId('method-button').addEventListener('click', () => {
  layersControl.open = false;
  guide.showModal();
});
guide.addEventListener('close', () => layersControl.querySelector('summary').focus());

const validPoint = point => Array.isArray(point) && point.length === 2 && point.every(Number.isFinite) &&
  Math.abs(point[0]) <= 90 && Math.abs(point[1]) <= 180;

async function fetchSnapshot(name) {
  try {
    const response = await fetch(`./data/${name}.json`, { cache: 'no-cache' });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

function httpsLink(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' ? url.href : null;
  } catch {
    return null;
  }
}

function popupContent(title, lines, source) {
  const popup = document.createElement('div');
  const heading = document.createElement('strong');
  heading.textContent = title;
  popup.append(heading);
  for (const value of lines.filter(Boolean)) {
    const line = document.createElement('p');
    line.textContent = value;
    popup.append(line);
  }
  if (source) {
    const link = document.createElement('a');
    link.href = source;
    link.textContent = 'Sighting record';
    popup.append(link);
  }
  return popup;
}

function travelBearing(start, end) {
  const radians = Math.PI / 180;
  const latStart = start[0] * radians;
  const latEnd = end[0] * radians;
  const longChange = (end[1] - start[1]) * radians;
  const east = Math.sin(longChange) * Math.cos(latEnd);
  const north = Math.cos(latStart) * Math.sin(latEnd) - Math.sin(latStart) * Math.cos(latEnd) * Math.cos(longChange);
  return (Math.atan2(east, north) / radians + 360) % 360;
}

function shortOutlook(snapshot, now) {
  const estimate = snapshot?.outlook;
  const basis = Date.parse(estimate?.basisAt);
  const end = Date.parse(estimate?.endAt);
  if (!validPoint(estimate?.start) || !validPoint(estimate?.end) || !Number.isFinite(basis) ||
      end - basis !== 30 * minute || basis > now || now - basis > day ||
      !Number.isFinite(estimate.radiusMeters) || estimate.radiusMeters <= 0 ||
      !Number.isInteger(estimate.reportCount) || estimate.reportCount < 3) return null;

  return {
    label: '30 min',
    title: '30-minute outlook',
    start: estimate.start,
    center: estimate.end,
    radius: estimate.radiusMeters,
    basis,
    end,
    expires: basis + day,
    locality: estimate.locality
  };
}

function multiDayOutlooks(snapshot, now) {
  const basis = Date.parse(snapshot?.basis_at);
  const expires = Date.parse(snapshot?.expires_at);
  if (snapshot?.status !== 'active' || !validPoint(snapshot.start) ||
      !Number.isFinite(basis) || basis > now || !Number.isFinite(expires) || now >= expires ||
      !Array.isArray(snapshot.zones)) return [];

  return snapshot.zones
    .filter(zone => Number.isInteger(zone?.horizon_days) && zone.horizon_days > 0 &&
      now < basis + zone.horizon_days * day && validPoint(zone.center) &&
      Number.isFinite(zone.radius_km) && zone.radius_km > 0 &&
      Number.isFinite(zone.coverage_pct) && zone.coverage_pct > 0 && zone.coverage_pct <= 100)
    .sort((a, b) => a.horizon_days - b.horizon_days)
    .map(zone => ({
      label: `${zone.horizon_days} ${zone.horizon_days === 1 ? 'day' : 'days'}`,
      title: `${zone.horizon_days}-day outlook`,
      start: snapshot.start,
      center: zone.center,
      radius: zone.radius_km * 1000,
      bearing: zone.bearing_degrees,
      coverage: zone.coverage_pct,
      basis,
      end: basis + zone.horizon_days * day,
      expires: Math.min(expires, basis + zone.horizon_days * day)
    }));
}

async function startMap(L) {
  const map = L.map('map', {
    zoomControl: false, scrollWheelZoom: 'center', minZoom: 6, maxZoom: 15,
    zoomAnimation: !reducedMotion.matches, fadeAnimation: !reducedMotion.matches,
    markerZoomAnimation: !reducedMotion.matches
  })
    .setView(region.center, region.zoom);
  L.control.zoom({ position: 'topright' }).addTo(map);
  const outlookTrigger = byId('outlook-trigger');
  const outlookPanel = byId('outlook-panel');
  const setOutlookPanel = open => {
    outlookPanel.hidden = !open;
    outlookTrigger.setAttribute('aria-expanded', String(open));
  };
  map.on('click', () => {
    layersControl.open = false;
    setOutlookPanel(false);
  });
  layersControl.addEventListener('toggle', () => {
    if (layersControl.open) setOutlookPanel(false);
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || guide.open) return;
    if (!outlookPanel.hidden) {
      setOutlookPanel(false);
      outlookTrigger.focus();
    } else if (layersControl.open) {
      layersControl.open = false;
      layersControl.querySelector('summary').focus();
    }
  });

  const basemap = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
  });
  let tileLoads = 0;
  let tileFailures = 0;
  basemap.on('tileload', () => {
    tileLoads += 1;
    byId('map-error').hidden = true;
  });
  basemap.on('tileerror', () => {
    tileFailures += 1;
    if (tileFailures >= 3 && !tileLoads) byId('map-error').hidden = false;
  });
  basemap.addTo(map);

  const verifiedLayer = L.layerGroup();
  const reportLayer = L.layerGroup();
  const outlookLayer = L.layerGroup();
  const routeLayer = L.layerGroup();
  map.createPane('reportSpreads').style.zIndex = '380';
  map.createPane('reportRoute').style.zIndex = '390';
  map.createPane('reportOutlook').style.zIndex = '395';
  const verifiedToggle = byId('verified-toggle');
  const reportsToggle = byId('reports-toggle');
  const outlookToggle = byId('outlook-toggle');
  const routeToggle = byId('route-toggle');

  const now = Date.now();
  const [data, forecast, groupsData, ridgeData, zoneData] = await Promise.all(
    ['sightings', 'forecast', 'report-groups', 'report-ridge-outlook', 'report-zone-outlook'].map(fetchSnapshot)
  );

  const verified = Array.isArray(data?.sightings) ? data.sightings : [];
  byId('photo-attribution').hidden = !verified.some(sighting => sighting?.dataset_url);
  const sightingsByPod = new Map();
  verified.filter(sighting => sighting?.status === 'verified' && sighting.group &&
    validPoint([sighting.latitude, sighting.longitude]) && Date.parse(sighting.observed_at) <= now)
    .sort((a, b) => Date.parse(b.observed_at) - Date.parse(a.observed_at))
    .forEach(sighting => {
      if (!sightingsByPod.has(sighting.group)) sightingsByPod.set(sighting.group, sighting);
    });

  const podSelect = byId('confirmed-pod');
  const locate = byId('locate-sighting');
  const sightingLink = byId('sighting-source');
  const verifiedPoints = [];
  let marker;
  let routeTimer;

  function renderSighting(sighting) {
    verifiedLayer.clearLayers();
    verifiedPoints.length = 0;
    clearTimeout(routeTimer);
    if (!sighting) {
      byId('pod-name').textContent = 'No confirmed sighting';
      return;
    }

    const age = Date.now() - Date.parse(sighting.observed_at);
    const archived = !data.demo && age >= 14 * day;
    const location = [sighting.latitude, sighting.longitude];
    const observed = pacificDate.format(new Date(sighting.observed_at));
    const observedTime = pacificTime.format(new Date(sighting.observed_at));
    const sightingSource = httpsLink(sighting.source_url);
    const title = data.demo ? 'Example sighting' : archived ? 'Archived encounter' : 'Confirmed sighting';
    byId('pod-name').textContent = sighting.group;
    byId('last-observed').textContent = archived ? `Archive · ${observed}` : observedTime;
    if (data.demo) byId('sighting-label').textContent = 'Example sighting';
    byId('verified-layer-label').textContent = title;
    byId('verified-description').textContent = data.demo
      ? 'Example sighting based on synthetic data.'
      : 'Choose a pod in Layers to see its latest confirmed encounter or photo-identified member.';
    sightingLink.hidden = !sightingSource;
    if (sightingSource) sightingLink.href = sightingSource;

    const podForecast = forecast?.by_pod?.[sighting.group] ?? forecast;
    const forecastPath = Array.isArray(podForecast?.path)
      ? podForecast.path.map(point => [point?.latitude, point?.longitude]).filter(validPoint)
      : [];
    const horizon = podForecast?.horizon_hours ?? 6;
    const expires = Math.min(6, horizon) * 60 * minute;
    const hasForecast = (data.demo || (!sighting.approximate && age < expires)) &&
      forecastPath.length && podForecast.group === sighting.group && podForecast.generated_from === sighting.observed_at;
    byId('track-status').textContent = hasForecast ? `${horizon}-hour pod outlook` : '';
    verifiedPoints.push(location);
    if (hasForecast) {
      L.polyline([location, ...forecastPath], { color: '#15202a', weight: 7, interactive: false }).addTo(verifiedLayer);
      L.polyline([location, ...forecastPath], { color: '#fff', weight: 3, dashArray: '7 7', interactive: false }).addTo(verifiedLayer);
      verifiedPoints.push(...forecastPath);
      if (!data.demo) routeTimer = window.setTimeout(() => {
        const visible = verifiedToggle.checked;
        renderSighting(sighting);
        verifiedToggle.checked = visible;
        updateVisibleLayers();
      }, expires - age + 50);
    }

    const ids = Array.isArray(sighting.individual_ids) ? sighting.individual_ids.join(', ') : '';
    marker = L.marker(location, {
      icon: L.divIcon({
        className: 'confirmed-marker',
        html: '<img src="./podline.svg" alt="">',
        iconSize: [38, 38]
      }),
      title: `${sighting.group} · ${title}`,
      alt: `${sighting.group} · ${title}`,
      zIndexOffset: 500
    }).bindPopup(popupContent(`${sighting.group} · ${title}`, [
      sighting.locality, observedTime, [sighting.source, sighting.reference].filter(Boolean).join(' · '),
      ids ? `Photo IDs · ${ids}` : '', sighting.approximate ? 'Approximate location' : ''
    ], sightingSource)).addTo(verifiedLayer);

    locate.setAttribute('aria-label', archived ? 'Show archived encounter on the map' : 'Show confirmed sighting on the map');
    locate.title = archived ? 'Show archive' : 'Show sighting';
    locate.disabled = false;
    verifiedToggle.checked = !archived;
    verifiedToggle.disabled = false;
  }

  for (const group of [...sightingsByPod.keys()].sort((a, b) => a.localeCompare(b))) {
    const option = document.createElement('option');
    option.value = group;
    option.textContent = group;
    podSelect.append(option);
  }
  podSelect.hidden = sightingsByPod.size < 2;
  const newest = sightingsByPod.values().next().value;
  if (newest) podSelect.value = newest.group;
  renderSighting(newest);
  podSelect.addEventListener('change', () => {
    renderSighting(sightingsByPod.get(podSelect.value));
    updateVisibleLayers();
    if (verifiedToggle.checked && !map.getBounds().pad(-.1).contains(marker.getLatLng())) {
      map.panTo(marker.getLatLng(), { animate: !reducedMotion.matches });
    }
  });
  locate.addEventListener('click', () => {
    if (!marker) return;
    verifiedToggle.checked = true;
    updateVisibleLayers();
    map.setView(marker.getLatLng(), Math.max(10, map.getZoom()), { animate: !reducedMotion.matches });
    marker.openPopup();
  });

  const groupsUpdated = Date.parse(groupsData?.updated_at);
  const hasGroupData = Array.isArray(groupsData?.groups) && Number.isFinite(groupsUpdated);
  const groups = hasGroupData ? groupsData.groups.filter(group => {
    const latestAt = Date.parse(group?.latest_at);
    return validPoint([group?.latitude, group?.longitude]) && latestAt <= now && now - latestAt <= 14 * day &&
      Number.isSafeInteger(group.report_count) && group.report_count > 0;
  }) : [];
  const reportPoints = groups.map(group => [group.latitude, group.longitude]);
  const groupsStale = !hasGroupData || now - groupsUpdated > day;
  function renderReportGroups() {
    reportLayer.clearLayers();
    const clusters = [];
    for (const [index, group] of groups.entries()) {
      const location = reportPoints[index];
      const position = map.project(location);
      const nearby = clusters.find(cluster => cluster.position.distanceTo(position) < 42);
      if (nearby) nearby.groups.push(group);
      else clusters.push({ location, position, groups: [group] });
    }

    for (const cluster of clusters) {
      const { location } = cluster;
      const combined = cluster.groups.length > 1;
      const quantity = cluster.groups.reduce((count, group) => count + group.report_count, 0);
      const count = `${quantity} unverified ${quantity === 1 ? 'report' : 'reports'}`;
      const [group] = cluster.groups;
      const locality = combined ? 'Report groups' : group.label || 'Salish Sea';
      const title = combined ? `${count} · Zoom in to see groups` : `${locality} · ${count}`;
      const icon = L.divIcon({
        className: 'cluster-marker', iconSize: [28, 28], html: `<span>${quantity}</span>`
      });
      const badge = L.marker(location, { title, alt: title, icon });
      if (combined && map.getZoom() < map.getMaxZoom()) {
        badge.on('click', () => map.setView(location, Math.min(map.getZoom() + 2, map.getMaxZoom()), {
          animate: !reducedMotion.matches
        }));
      } else {
        const radius = Number.isFinite(group.radius_km) && group.radius_km > 0 ? group.radius_km : 0;
        const sourceCredits = Array.isArray(group.sources) ? group.sources.filter(source => typeof source === 'string') : [];
        if (!combined && radius) {
          L.circle(location, { pane: 'reportSpreads', radius: radius * 1000, interactive: false,
            color: '#76ddca', weight: 1, opacity: .6, fillOpacity: .07 }).addTo(reportLayer);
        }
        badge.bindPopup(popupContent(locality, [
          count, `Latest ${pacificTime.format(new Date(group.latest_at))}`,
          !combined && radius ? `Report spread · ${Number(radius.toFixed(1))} km radius` : '',
          'Pod identity unverified', ...sourceCredits
        ]));
      }
      badge.addTo(reportLayer);
    }
  }
  renderReportGroups();
  map.on('zoomend', renderReportGroups);
  reportsToggle.disabled = groups.length === 0;
  reportsToggle.checked = groups.length > 0;
  byId('reports-status').textContent = groups.length
    ? `${groups.length} ${groups.length === 1 ? 'group' : 'groups'} · ${groupsStale ? 'Snapshot may be stale' : 'Past 14 days'}`
    : hasGroupData ? 'No reports in the past 14 days' : 'Reports unavailable';

  const reportsSource = httpsLink(groupsData?.source_url);
  const reportsLicense = httpsLink(groupsData?.license_url);
  if (reportsSource) byId('reports-source').href = reportsSource;
  if (reportsLicense) byId('reports-license').href = reportsLicense;

  const nearTerm = !groupsStale ? shortOutlook(ridgeData, now) : null;
  const longerTerm = !groupsStale ? multiDayOutlooks(zoneData, now) : [];
  const options = [...(nearTerm ? [nearTerm] : []), ...longerTerm];
  let selection = nearTerm?.end <= now && longerTerm.length ? 1 : 0;
  const nextPath = longerTerm.length && Array.isArray(zoneData?.path) ? zoneData.path.filter(validPoint) : [];
  const observedPath = !nextPath.length && Array.isArray(zoneData?.historical_path)
    ? zoneData.historical_path.filter(validPoint) : [];
  const route = nextPath.length >= 2 ? nextPath : observedPath;
  if (route.length >= 2) {
    byId('route-option').hidden = false;
    byId('route-guide').hidden = false;
    const historical = route === observedPath;
    const routeName = historical ? 'Historical report sequence' : 'Likely report path';
    const history = zoneData.historical_pattern;
    const years = Array.isArray(history?.years) ? history.years.filter(Number.isInteger).length : 0;
    const hasCounts = Number.isInteger(history?.matched_days) && Number.isInteger(history?.eligible_days) &&
      years > 0;
    byId('route-label').textContent = routeName;
    if (historical) {
      byId('route-description').textContent = hasCounts
        ? `Recurring in ${history.matched_days} of ${history.eligible_days} eligible report days across ${years} years. Pod identity is unknown.`
        : 'A past pattern in report locations. Pod identity is unknown.';
    }
    routeToggle.disabled = false;
    routeToggle.checked = false;
    L.polyline(route, {
      pane: 'reportRoute', color: '#b7adfa', weight: 3, opacity: .96, dashArray: '6 7'
    }).bindTooltip(routeName, { className: 'map-tooltip', sticky: true }).addTo(routeLayer);
  }

  const horizons = byId('horizons');
  const horizonButtons = options.map((option, index) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = option.label;
    button.addEventListener('click', () => {
      selection = index;
      outlookToggle.checked = true;
      renderOutlook();
      const center = options[selection]?.center;
      if (center && !map.getBounds().pad(-.12).contains(center)) fitSightings();
    });
    horizons.append(button);
    return button;
  });
  outlookToggle.checked = false;
  outlookTrigger.addEventListener('click', () => {
    const open = outlookPanel.hidden;
    layersControl.open = false;
    setOutlookPanel(open);
    if (open && !outlookToggle.disabled && !outlookToggle.checked) {
      outlookToggle.checked = true;
      renderOutlook();
    }
  });

  function updateVisibleLayers() {
    for (const [toggle, layer] of [[verifiedToggle, verifiedLayer], [reportsToggle, reportLayer],
      [outlookToggle, outlookLayer], [routeToggle, routeLayer]]) {
      if (!toggle.disabled && toggle.checked) layer.addTo(map);
      else layer.remove();
    }
  }

  function renderOutlook() {
    const status = byId('outlook-status');
    const note = byId('outlook-note');
    const renderedAt = Date.now();
    const isAvailable = option => option?.expires > renderedAt;
    outlookLayer.clearLayers();
    if (!isAvailable(options[selection])) selection = options.findIndex(isAvailable);
    const option = options[selection];
    horizonButtons.forEach((button, index) => {
      button.disabled = !isAvailable(options[index]);
      button.setAttribute('aria-pressed', String(index === selection));
    });
    horizons.hidden = horizonButtons.filter(button => !button.disabled).length < 2;
    outlookToggle.disabled = !option;
    outlookTrigger.dataset.active = String(Boolean(option && outlookToggle.checked));
    if (!option) {
      status.textContent = groupsStale ? 'Waiting for an updated report snapshot'
        : 'No current report outlook';
      note.hidden = true;
      updateVisibleLayers();
      return;
    }

    const shape = { pane: 'reportOutlook', color: '#ffca72', interactive: false };
    L.circle(option.center, { ...shape, radius: option.radius, weight: 2,
      dashArray: '5 6', fillOpacity: .17 }).addTo(outlookLayer);
    const bearing = option.coverage ? option.bearing : travelBearing(option.start, option.center);
    if (Number.isFinite(bearing) && map.distance(option.start, option.center) > 300) {
      L.polyline([option.start, option.center], { ...shape, weight: 2, dashArray: '4 6' }).addTo(outlookLayer);
      const arrow = L.divIcon({ className: 'forecast-arrow', iconSize: [24, 24],
        html: `<span style="transform:rotate(${bearing}deg)"><svg width="24" height="24" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="m12 2 8 18-8-4-8 4z"/></svg></span>` });
      const arrowPosition = option.start.map((coordinate, index) => coordinate + .64 * (option.center[index] - coordinate));
      L.marker(arrowPosition, { icon: arrow, interactive: false, keyboard: false, zIndexOffset: 600 }).addTo(outlookLayer);
    }
    const past = renderedAt >= option.end;
    status.textContent = outlookToggle.checked
      ? [past ? `Past ${option.title}` : option.title, option.locality].filter(Boolean).join(' · ')
      : 'Outlook hidden';
    note.hidden = !outlookToggle.checked;
    note.textContent = option.coverage ? `${option.radius / 1000} km radius · ${option.coverage}% coverage target`
      : longerTerm.length ? 'Estimated report zone' : 'Multi-day outlook unavailable';
    updateVisibleLayers();
  }

  function fitSightings() {
    const option = options[selection];
    const points = [
      ...(verifiedToggle.checked ? verifiedPoints : []),
      ...(reportsToggle.checked ? reportPoints : []),
      ...(outlookToggle.checked && option ? [option.start, option.center] : []),
      ...(routeToggle.checked && !routeToggle.disabled ? route : [])
    ];
    if (points.length) {
      map.fitBounds(points, {
        animate: !reducedMotion.matches,
        paddingTopLeft: compact.matches ? [32, 40] : [60, 40],
        paddingBottomRight: compact.matches ? [52, 35] : [78, 110],
        maxZoom: 10
      });
    } else {
      map.setView(region.center, region.zoom);
    }
  }

  byId('center-map').addEventListener('click', fitSightings);
  for (const toggle of [verifiedToggle, reportsToggle, routeToggle]) {
    toggle.addEventListener('change', updateVisibleLayers);
  }
  outlookToggle.addEventListener('change', renderOutlook);
  renderOutlook();
  fitSightings();

  const changes = new Set(options.flatMap(option => [option.end, option.expires]));
  for (const change of changes) {
    if (change > now) window.setTimeout(renderOutlook, change - now + 50);
  }
}

if (globalThis.L) startMap(globalThis.L).catch(() => {
  byId('map-error').textContent = 'The map could not load.';
  byId('map-error').hidden = false;
});
else {
  byId('map-error').textContent = 'The map could not load.';
  byId('map-error').hidden = false;
}
