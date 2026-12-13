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

## Forecast and environmental validation

The baseline updates at each refresh. It combines velocity estimates from recent verified observations of the same pod, with a three-hour weighting half-life, and withholds live forecasts when the latest observation is six hours old. The public map shows the most recent observation and the estimated path. The line is a movement baseline and can cross land.

- Join verified pod tracks to SalishSeaCast temperature and currents by location, depth and timestamp. Preserve missing values and document grid coverage.
- Train foraging models on observed behavior or prey measurements. Keep fish-eating and mammal-eating populations separate and account for uneven sighting effort.
- Compare the movement baseline against a model using traffic density and underwater noise. Use vessel traffic as a candidate penalty and land as a route constraint. Ferry corridors can still be crossed.
- Evaluate on later, held-out pod tracks before activating environmental predictors. Measure both distance error and availability of forecasts.

Useful sources: [OBIS API](https://api.obis.org/), [Orca Network Whale Sighting Network](https://orcanetwork.org/our-programs/whale-sighting-network/), and [SalishSeaCast ERDDAP](https://salishsea.eos.ubc.ca/erddap/).
