const [sightingsResponse, forecastResponse] = await Promise.all([
  fetch('./data/sightings.json'),
  fetch('./data/forecast.json')
]);

if (!sightingsResponse.ok || !forecastResponse.ok) throw new Error('Tracker data could not be loaded.');
const sightingsData = await sightingsResponse.json();
const forecast = await forecastResponse.json();

const map = L.map('map', { zoomControl: false, scrollWheelZoom: false }).setView([48.42, -123.25], 8);
new ResizeObserver(() => map.invalidateSize({ pan: false })).observe(document.querySelector('#map'));
L.control.zoom({ position: 'bottomright' }).addTo(map);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  maxZoom: 15,
  attribution: '&copy; OpenStreetMap contributors'
}).addTo(map);

const icon = status => L.divIcon({
  className: '',
  html: `<div class="orca-marker ${status === 'historical' ? 'historical' : ''}"></div>`,
  iconSize: [18, 18], iconAnchor: [9, 9]
});

for (const sighting of sightingsData.sightings) {
  const marker = L.marker([sighting.latitude, sighting.longitude], { icon: icon(sighting.status) }).addTo(map);
  marker.bindPopup(`<strong>${sighting.group || 'Orca occurrence'}</strong><br>${new Date(sighting.observed_at).toLocaleString()}<br><span class="popup-source">${sighting.status} · ${sighting.source}</span>`);
}

const track = sightingsData.sightings.filter(s => s.status === 'verified' && s.group === forecast.group).map(s => [s.latitude, s.longitude]);
L.polyline(track, { color:'#000000', weight:3, opacity:.85 }).addTo(map);
L.polyline(forecast.path.map(p => [p.latitude,p.longitude]), { color:'#4a4a4a', weight:4, dashArray:'8 8' }).addTo(map);
const last = forecast.path.at(-1);
L.circle([last.latitude,last.longitude], { radius:last.uncertainty_km*1000, color:'#4a4a4a', weight:2, fillColor:'#4a4a4a', fillOpacity:.16, dashArray:'5 8' }).addTo(map);
map.fitBounds([...track, ...forecast.path.map(p => [p.latitude, p.longitude])], { padding: [55, 55], maxZoom: 10 });

document.querySelector('#pod-name').textContent = forecast.group;
document.querySelector('#confidence').textContent = `${forecast.confidence} confidence`;
document.querySelector('#last-observed').textContent = new Date(forecast.generated_from).toLocaleString([], { month:'short', day:'numeric', hour:'numeric', minute:'2-digit' });
document.querySelector('#direction').textContent = `${forecast.heading_label} · ${Math.round(forecast.speed_kmh)} km/h`;
document.querySelector('#current').textContent = `${forecast.current.direction_label} · ${forecast.current.speed_kmh.toFixed(1)} km/h`;
document.querySelector('#outlook-copy').textContent = forecast.summary;
document.querySelector('#updated').textContent = `Data update: ${new Date(sightingsData.updated_at).toLocaleString()}`;

const dialog = document.querySelector('#method-dialog');
document.querySelector('#method-button').addEventListener('click', () => dialog.showModal());

if (sightingsData.demo) {
  document.querySelector('.live').textContent = 'Demo · synthetic sightings';
  document.querySelector('.panel-head .eyebrow').textContent = 'Example track';
  document.querySelector('#current').textContent = 'Synthetic model input';
}

const currentStatus = document.querySelector('#current-status');
fetch('./data/currents.json').then(response => {
  if (!response.ok) throw new Error('Snapshot unavailable');
  return response.json();
}).then(snapshot => {
  const layer = L.layerGroup();
  for (const [index, vector] of snapshot.vectors.entries()) {
    if (index % 3 !== 0) continue;
    const speed = Math.hypot(vector.east_ms, vector.north_ms);
    if (speed < 0.03) continue;
    const angle = Math.atan2(vector.east_ms, vector.north_ms) * 180 / Math.PI;
    const icon = L.divIcon({
      className: 'current-vector',
      html: `<span style="transform:rotate(${angle}deg)">↑</span>`,
      iconSize: [18, 18], iconAnchor: [9, 9]
    });
    L.marker([vector.latitude, vector.longitude], {icon})
      .bindTooltip(`${speed.toFixed(2)} m/s · NOAA HF radar`).addTo(layer);
  }
  layer.addTo(map);
  L.control.layers({}, {'NOAA surface currents': layer}).addTo(map);
  const time = new Date(snapshot.observed_at);
  const stale = Date.now() - time.getTime() > 12 * 3600000;
  currentStatus.textContent = `NOAA surface currents · ${time.toLocaleString()}${stale ? ' · stale' : ''}`;
}).catch(() => {
  currentStatus.textContent = 'NOAA current snapshot unavailable';
});
