const map = L.map('map', { scrollWheelZoom: false }).setView([48.42, -123.25], 8);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  maxZoom: 15, attribution: '&copy; OpenStreetMap contributors'
}).addTo(map);
const status = document.querySelector('#track-status');
document.querySelector('#method-button').addEventListener('click', () => {
  document.querySelector('#method-dialog').showModal();
});

try {
  const [data, forecast] = await Promise.all(['sightings', 'forecast'].map(async name => {
    const response = await fetch(`./data/${name}.json`);
    if (!response.ok) throw new Error(`Could not load ${name}`);
    return response.json();
  }));
  const verified = data.sightings.filter(s => s.group && s.status === 'verified');
  const latest = verified.sort((a, b) => Date.parse(b.observed_at) - Date.parse(a.observed_at))[0];
  if (!latest) {
    status.textContent = 'Waiting for a verified pod sighting.';
  } else {
    const location = [latest.latitude, latest.longitude];
    const observed = new Date(latest.observed_at).toLocaleString([], {
      month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit',
      timeZone: 'America/Los_Angeles', timeZoneName: 'short'
    });
    document.querySelector('#pod-name').textContent = latest.group;
    document.querySelector('.live').textContent = data.demo ? 'Synthetic demo' : 'Salish Sea';
    document.querySelector('#last-observed').textContent = observed;
    L.circleMarker(location, {radius: 8, color: '#fff', weight: 3, fillColor: '#000', fillOpacity: 1})
      .addTo(map).bindTooltip(data.demo ? 'Example observation' : 'Last known location');
    map.setView(location, 10);
    if (forecast?.path?.length && forecast.group === latest.group && forecast.generated_from === latest.observed_at) {
      const path = forecast.path.map(p => [p.latitude, p.longitude]);
      L.polyline(path, { color: '#000', weight: 7, opacity: .85 }).addTo(map);
      L.polyline(path, { color: '#fff', weight: 3, dashArray: '7 7' }).addTo(map);
      map.fitBounds([location, ...path], {padding: [36, 36], maxZoom: 10});
      status.textContent = data.demo ? 'Example six-hour path' : 'Six-hour estimated path';
      document.querySelector('#path-key').hidden = false;
    } else {
      status.textContent = 'Waiting for enough recent sightings of this pod.';
    }
  }
} catch {
  status.textContent = 'Track data is temporarily unavailable.';
}
