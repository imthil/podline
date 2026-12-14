# Podline

Podline maps sourced orca sightings and report outlooks in the Salish Sea. It runs on GitHub Pages with no application server.

> [!IMPORTANT]
Choose a pod in **Layers**. The default view shows the newest source-confirmed sighting, with older records available in the archive after 14 days. Select the orca marker for the observation time, location, and photo IDs.

## Photo identifications

GitHub Actions refreshes [Happywhale photo-ID records via OBIS-SEAMAP](https://seamap.env.duke.edu/dataset/1718/html) once a day and uses their latest sighting per matched pod. Podline matches a published photo identification to the [Orca Behavior Institute roster](https://www.orcabehaviorinstitute.org/meet-the-southern-resident-orcas). That identifies the photographed member's pod. The noncommercial archive is attributed under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). Podline publishes factual metadata and source links, with no photos copied into the site.

The refresh also includes reviewed records from [Orca Network](https://myemail.constantcontact.com/December-11--2026-WS-Report--K-Pod---L-Pod-visit-Puget-Sound--L-Pod-makes-their-way-south-in-the-Tacoma-Narrows---T68--T68A----s.html?soid=1101447505873&aid=gbsX3Ds4z78) and the [Center for Whale Research](https://www.whaleresearch.com/encounters-map-2026). The published locations in these sources are approximate map pins.

## What the MVP includes

- Full-screen Leaflet map with an orca marker for the latest public-ready pod observation and a separate forecast when verified track data is available
- A short-horizon baseline forecast derived from consecutive verified observations
- Data provenance and a plain-language methodology panel
- Optional SalishSea.io report groups with a two-week window, an area count, and a ring showing geographic spread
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

Photo-confirmed routes additionally require `photo_identified: true`, a HTTPS `source_url`, `approximate: false`, location accuracy of at most 500 m in `location_accuracy_m`, a publisher `track_id`, and the timestamp the observation became available in `available_at`. The route gate evaluates one-hour positions per pod against holding position and the existing weighted-velocity model on the same later observations. Both comparisons need reliable gains across independent days. A passing pod still needs a fresh same-track observation to show a route. Run `python3 scripts/photo_route_validation.py data/sightings.json` to inspect the paired-case results.

## Open recent reports

The separate reports layer uses the public [SalishSea.io Marine Mammal Occurrences archive](https://salishsea.io/datasets/occurrences-v1) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The importer rounds coordinates to two decimal places and groups nearby reports from the last 14 days. The map displays up to 12 groups, ordered by their latest report. A ring shows the spread of each group's report locations, including coordinate rounding. Some timestamps record when a report was entered. The archive does not establish pod identity.

The GitHub Pages job is scheduled every 15 minutes. It stages the aggregated groups and outlook snapshots. The full normalized archive is refreshed in the Actions runner's temporary directory. To keep a local copy for replay, run `python3 scripts/refresh_recent_reports.py --history .podline/report-history.json`. A failed download uses the checked-in fallback, filtered to the same 14-day window and labeled with its original update time.

The optional report-based movement estimate uses three reports from the same named water area and source collection, within the previous 24 hours. Successive reports must be 15–90 minutes apart, imply movement of at least 1.5 km and at most 15 km/h, and agree in heading within 75 degrees. GitHub Actions runs a frozen lightweight ridge model that predicts the 30-minute displacement relative to the last report, capped at 5 km. The shaded endpoint area is heuristic. The page labels expired estimates as past. The input reports can mix different groups, and the line has no coastline constraints. This layer is independent of the verified pod forecast.

The one- to three-day outlook finds historical reports from similar starting areas and times of year. Each refresh incorporates newly matured examples and recalibrates the circle from previous forecast errors. A horizon needs to beat holding the last location in a chronological replay with both one- and six-hour assumed reporting delays. The circle targets 80% coverage of follow-up report locations. Its bearing points toward the report zone. A predicted route requires evidence of directional skill over a season-only baseline. The optional historical sequence layer illustrates recurring sequences of reported areas and shows how often they occurred on comparable archive days.

Replay the model locally with `node scripts/report-zone-model.mjs --history .podline/report-history.json --backtest`. The report outlook and its model inputs are separate from the verified pod forecast.

## Forecast and environmental validation

The baseline updates at each refresh. It combines velocity estimates from recent verified observations of the same pod, with a three-hour weighting half-life, and withholds live forecasts when the latest observation is six hours old. The public map shows the most recent observation and the estimated path. The line is a movement baseline and can cross land.

- Join verified pod tracks to SalishSeaCast temperature and currents by location, depth and timestamp. Preserve missing values and document grid coverage.
- Train foraging models on observed behavior or prey measurements. Keep fish-eating and mammal-eating populations separate and account for uneven sighting effort.
- Compare the movement baseline against a model using traffic density and underwater noise. Use vessel traffic as a candidate penalty and land as a route constraint. Ferry corridors can still be crossed.
- Evaluate on later, held-out pod tracks before activating environmental predictors. Measure both distance error and availability of forecasts.

See [the backtest report](BACKTEST.md) for reproducible results and data sources.
