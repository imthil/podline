# Podline

Podline is a conservation-first prototype for viewing sourced orca sightings and a transparent six-hour movement outlook in the Salish Sea. It is designed to run on GitHub Pages with no application server.

> [!IMPORTANT]
> The public fallback is an approximate, historical J Pod encounter from the [Center for Whale Research](https://www.whaleresearch.com/2024-119). The map labels it as a research archive and withholds a movement forecast.

## What the MVP includes

- Responsive Leaflet map with the latest public-ready pod observation and a forecast when recent track data is available
- A short-horizon baseline forecast derived from consecutive verified observations
- Data provenance and a plain-language methodology panel
- Optional recent reports from SalishSea.io, displayed as approximate locations with the reported timestamp and source credit
- Scheduled GitHub Pages deployment with NOAA surface-current observations available separately from the forecast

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

Set the Actions secret `PODLINE_SIGHTINGS_URL` to an authorized HTTPS export containing `{"sightings":[...]}`. Supply a rolling snapshot with at least the last 12 hours of each covered pod's vetted observations. The export owner should approve public display of the supplied locations and times. Only the fields below enter the public sightings snapshot:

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

Only rows marked `verified` by the export owner, with a stable pod identity and an actual observation timestamp including its UTC offset, enter the forecast. The feed retains the archive fallback when unavailable. Acartia and Whale Alert responses sampled for this project contained trust flags and a record `created` field but lacked both a dedicated pod ID and a separate observation timestamp. They are excluded from automatic pod forecasting.

## Open recent reports

The separate reports layer reads the public [SalishSea.io Marine Mammal Occurrences archive](https://salishsea.io/datasets/occurrences-v1) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The importer keeps up to 50 orca reports from the last seven days, rounds coordinates to two decimal places, and credits SalishSea.io and the source collection. Times are labeled as reported because some records reflect report entry. Pod IDs are unverified in this archive. The reports snapshot is independent of the verified marker and forecast inputs.

The GitHub Pages job is scheduled every 15 minutes. A failed download leaves the checked-in reports snapshot available with its original date.

The optional report-based movement estimate uses three reports from the same named water area and source collection, within the previous 24 hours. Successive reports must be 15–90 minutes apart, imply movement of at least 1.5 km and at most 15 km/h, and agree in heading within 75 degrees. GitHub Actions runs a frozen lightweight ridge model that predicts the 30-minute displacement relative to the last report, capped at 5 km. The shaded endpoint area is heuristic. The page labels expired estimates as past. The input reports can mix different groups, and the line has no coastline constraints. This layer is independent of the verified pod forecast.

## Forecast and environmental validation

The baseline updates at each refresh. It combines velocity estimates from recent verified observations of the same pod, with a three-hour weighting half-life, and withholds live forecasts when the latest observation is six hours old. The public map shows the most recent observation and the estimated path. The line is a movement baseline and can cross land.

- Join verified pod tracks to SalishSeaCast temperature and currents by location, depth and timestamp. Preserve missing values and document grid coverage.
- Train foraging models on observed behavior or prey measurements. Keep fish-eating and mammal-eating populations separate and account for uneven sighting effort.
- Compare the movement baseline against a model using traffic density and underwater noise. Use vessel traffic as a candidate penalty and land as a route constraint. Ferry corridors can still be crossed.
- Evaluate on later, held-out pod tracks before activating environmental predictors. Measure both distance error and availability of forecasts.

See [the backtest report](BACKTEST.md) for reproducible results and data sources.
