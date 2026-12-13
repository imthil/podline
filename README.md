# Podline

Podline is a conservation-first prototype for viewing sourced orca sightings and a transparent six-hour movement outlook in the Salish Sea. It is designed to run on GitHub Pages with no application server.

> [!IMPORTANT]
> The checked-in sightings are synthetic demonstration records. Do not represent them as live whale positions. Replace them only with records you have permission to publish, and consider delaying or spatially generalizing sensitive locations.

## What the MVP includes

- Responsive Leaflet map with verified and historical records kept visually distinct
- A short-horizon baseline forecast derived from consecutive verified observations
- Increasing uncertainty with forecast time
- Data provenance and a plain-language methodology panel
- Six-hour GitHub Pages deployment that refreshes public OBIS occurrences and NOAA surface-current observations
- Toggleable NOAA HF radar layer with timestamp and stale-data label. Coverage varies and is mainly coastal. Displayed currents are independent of the synthetic movement example.

## Run locally

The site uses ES modules and `fetch`, so serve it over HTTP:

```bash
python3 -m http.server 8000
```

Then open `http://localhost:8000`.

## Publish with GitHub Pages

1. Push this repository to GitHub.
2. Open **Settings → Pages**.
3. Set **Source** to **GitHub Actions**.
4. Run **Publish Podline** from the Actions tab. Subsequent pushes to `main` and scheduled refreshes deploy automatically.

## Data contract

Partner sightings belong in `data/sightings.json` and must include:

```json
{
  "id": "stable-source-id",
  "group": "pod or group label",
  "observed_at": "2026-12-12T12:00:00Z",
  "latitude": 48.465,
  "longitude": -123.275,
  "status": "verified",
  "source": "publisher and record URL or identifier"
}
```

Only `verified` rows with a group label enter the forecast. OBIS records are intentionally marked `historical` because occurrence data is not the same thing as a current, staff-vetted report.

## Forecast limitations

The current model extrapolates the latest two verified locations, optionally adds 20% of an injected current vector, and expands a circular uncertainty estimate. It does **not** model prey, bathymetry, tides, vessel noise, pod identity uncertainty, social behavior, or coastline collision. Before operational use:

- obtain a licensed or partner sightings feed;
- ingest SalishSeaCast near-surface currents at the observed location and time;
- mask land and implausible routes;
- back-test forecasts against held-out tracks using distance error and calibration coverage;
- have a marine-mammal scientist review publication delay and precision.

Useful sources: [OBIS API](https://api.obis.org/), [Orca Network Whale Sighting Network](https://orcanetwork.org/our-programs/whale-sighting-network/), and [SalishSeaCast ERDDAP](https://salishsea.eos.ubc.ca/erddap/).
