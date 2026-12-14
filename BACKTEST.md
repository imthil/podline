# Forecast backtest

## Photo-confirmed pod routes

The 2024 research archive provided 64 encounters with two timed positions per encounter. There were zero cases with a previous leg and a later observation in the same encounter for scoring a movement forecast. The 2026 public research map provided 28 single-pod timed start points out of 114 encounters, with zero same-pod follow-ups within six hours. Its 2026 map is a record of published encounters, so its pin dates do not establish when each location was first available to a forecaster. [Center for Whale Research encounter map](https://www.whaleresearch.com/encounters-map-2026)

The Happywhale archive matched 64 timed regional photo identifications against the reviewed Southern Resident roster. Nineteen reported location accuracy of 500 m or better. Even when replaying those nineteen as if they had been available immediately and treating each pod's observations as one track, there were zero eligible one-hour forecast cases. Production requires an explicit track ID and availability timestamp. The map displays the sightings; the photo route gate has yet to pass for any pod. [Happywhale via OBIS-SEAMAP](https://seamap.env.duke.edu/dataset/1718/html)

## Thirty-minute report-based ridge model

The model fits along-heading and cross-heading displacement using two recent leg speeds, turning angle, and report intervals. Ridge penalty is fixed at 10. Inputs are standardized using the training set, and outputs are capped at 5 km. The published coefficients were frozen after fitting 340 cases whose target times predate 2026. No verified pod data enter this model.

On 49 held-out cases in 2026, mean endpoint error was **2.41 km for ridge**, **2.88 km for straight-line extrapolation**, and **3.09 km for holding the last report**. Giving each of the 34 days equal weight, the average improvement over holding position was 0.58 km (95% day-bootstrap interval 0.16–0.97 km). With a modeled 15-minute source delay and 15-minute refresh, 46 cases remained, with mean errors of 2.42 km for ridge and 3.16 km for holding position. A six-hour refresh yielded six cases.

The match is the next eligible report closest to 30 minutes (within five minutes either side) in the same collection and named water area. Reports had no verified shared pod identity and historical availability was simulated. These scores measure accuracy against later reports, with no independent measurement of actual whale location. The refresh simulation assumes GitHub jobs run on schedule.

To reproduce, download the [SalishSea.io archive](https://salishsea.io/datasets/occurrences-v1). The frozen model uses the archive snapshot downloaded December 12, 2026 (Pacific time). New archive editions can alter dates and coordinates:

```sh
python3 -B -c 'import json,sys; from datetime import datetime,timezone; from scripts.refresh_recent_reports import archive_reports; print(json.dumps(archive_reports(sys.argv[1],datetime.now(timezone.utc),window=None)))' /tmp/salishsea-occurrences-v1.zip \
  | node scripts/backtest_reports.mjs --ridge
```

Use `--export-ridge` in place of `--ridge` to reproduce the coefficients.

## One- to three-day report zones

The analog model matches earlier forecasts by season, report location, and report age. It refits from outcomes already available at each simulated issue time. A chronological replay scored forecasts issued every six hours in 2026 against the nearest later report within 12 hours of the target time. The table assumes a one-hour source delay.

| Horizon | Cases | Analog error | Hold last report | Season only | Observed circle coverage |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 day | 864 | 52.29 km | 64.17 km | 52.83 km | 84.49% |
| 2 days | 845 | 53.16 km | 67.83 km | 52.10 km | 83.08% |
| 3 days | 838 | 55.28 km | 70.65 km | 53.83 km | 83.41% |

All three forecasts also beat holding position when the assumed source delay was six hours. Improvement stayed positive at the lower 95% bootstrap bound when resampling 14-day blocks in both scenarios. The 80% target circles use errors from the preceding year. Coverage is measured only where a later report existed. The archive lacks historical ingest timestamps. Candidate settings were compared on 2026 results, so these are retrospective replay scores.

The analog model did not reliably improve on a season-only forecast, so the replay does not support a predicted migration path. Its outlooks describe possible areas of future reports from an archive with mixed groups and uneven reporting effort.

```sh
python3 scripts/refresh_recent_reports.py --archive /tmp/salishsea-occurrences-v1.zip --history .podline/report-history.json
node scripts/report-zone-model.mjs --history .podline/report-history.json --backtest
```

## Research encounters

The [October 2024 TidyTuesday snapshot](https://github.com/rfordatascience/tidytuesday/tree/main/data/2024/2024-10-15) transcribes [Center for Whale Research encounters](https://www.whaleresearch.com/encounters-map-2026). We accepted 64 encounters labeled J, K, or L alone (43 J, 15 L, 6 K). Each has a daytime Pacific clock time, two Salish Sea positions, a 15-minute to six-hour interval, and an implied speed at or below 25 km/h. Some source times lose AM/PM during transcription. The daylight and duration checks remove obvious inconsistencies but cannot verify every clock time. Start and end positions describe encounters with pod members and can differ from a pod's center.

Holding position yielded **9.20 km mean and 7.74 km median endpoint error**. These two-point encounters supplied **zero** same-encounter cases with both recent movement history and a later target. An endpoint test measures where a forecast ends at the next sighting time. It cannot establish which route the animals took between sightings.

## Prey and ferry evidence

- **Prey.** DFO Albion catch divided by fishing effort is an index of returning Fraser River Chinook. Using a two-day assumed availability lag and a seven-day maximum sample age yielded 29 matched origins. An exploratory rolling test scored seven later J Pod encounters after 12 earlier examples per fit. Mean endpoint error was 6.74 km holding position, 7.70 km using the average movement learned from those earlier encounters, and 7.46 km with the prey index. Seven examples are too few for a reliable conclusion, and the regional catch index does not measure prey at the whale's location. Original catch-report release times were unavailable. [DFO Albion test fishery](https://www.pac.dfo-mpo.gc.ca/fm-gp/fraser/albion-eng.html)
- **Ferry routes.** In the post-2020 cohort, 19 origins could be joined to WSDOT's mapped corridors. Only one later case met the exploratory training threshold. Corridor distance describes geography and measures neither ferry activity nor noise. CWR documented J Pod members crossing the Kingston–Edmonds ferry lanes during the featured encounter. [WSDOT routes](https://data.wsdot.wa.gov/geospatial/DOT_TDO/FerryRoutes/FerryRoutes.htm) · [CWR encounter](https://www.whaleresearch.com/2024-119)
- **Nearby vessels.** A separate pilot used 59 next-surfacing predictions of individual tagged Southern Resident whales over eight observation days. Holding out one day at a time, mean endpoint error was 47.5 m with movement alone and 49.7 m with a nearby-vessel bearing adjustment. Holding out the final three days gave 50.7 m and 49.7 m respectively (12 predictions). Only one eligible case had a prior ferry observation. The outcome is mixed and pertains to intervals of 15–300 seconds. [Houghton et al. study and supplements](https://doi.org/10.1371/journal.pone.0140119)

## Ocean conditions

**Temperature.** NOAA station observations matched 46 of 64 encounter origins. On 19 later J Pod encounters, mean error was 6.30 km holding position, 7.29 km from earlier average movement, and 9.44 km after adding water temperature. For this exploratory cohort, the temperature feature worsened prediction. The join used the preceding completed hour at a reporting station within 28 km and assumed a one-hour availability lag. Station water temperatures are a regional proxy. [NOAA CO-OPS API](https://api.tidesandcurrents.noaa.gov/api/prod/)

**Currents.** NOAA harmonic tidal predictions for 2022–2024 matched nine encounter origins within 15 km of an eligible station. That yielded zero held-out cases after imposing the 12 earlier same-pod example minimum. The predictions represent tidal flow at a specific instrument depth, excluding wind-driven circulation and other non-tidal currents. [NOAA current predictions](https://tidesandcurrents.noaa.gov/noaacurrents/Stations)

## Reproduce an evaluation

Use a private working directory for downloaded source tables and per-encounter matches. The public map contains an attributed historical fallback, and this repository records aggregate results.

```sh
python3 scripts/import_encounters.py /tmp/orcas.csv /tmp/podline-encounters.json
python3 scripts/backtest.py /tmp/podline-encounters.json
python3 scripts/match_ocean.py download /tmp/podline-noaa-temp.json --first-year 2017 --last-year 2024 --temperature-only
python3 scripts/match_ocean.py match /tmp/podline-noaa-temp.json /tmp/podline-encounters.json /tmp/podline-temp-features.json
python3 scripts/match_ocean.py download /tmp/podline-noaa-tides.json --first-year 2022 --last-year 2024
python3 scripts/match_ocean.py match /tmp/podline-noaa-tides.json /tmp/podline-encounters.json /tmp/podline-current-features.json
python3 scripts/match_public_proxies.py /tmp/podline-encounters.json /tmp/podline-proxies.json \
  --albion /tmp/podline-chinook-*.html --routes /tmp/podline-ferry.geojson
python3 scripts/import_encounters.py /tmp/orcas.csv /tmp/podline-matched.json \
  --conditions /tmp/podline-proxies.json --conditions /tmp/podline-current-features.json \
  --conditions /tmp/podline-temp-features.json
python3 scripts/backtest.py /tmp/podline-matched.json --min-train 12 --min-test 7
```

Download annual 2017–2024 Chinook catch reports via the Albion report linked above. Save [WSDOT ferry routes GeoJSON](https://data.wsdot.wa.gov/arcgis/rest/services/Shared/FerryRoutes/MapServer/1/query?where=1%3D1&outFields=Owner%2CDisplay&outSR=4326&f=geojson) to the routes file. The separate vessel pilot can be reproduced with the original study's public workbook:

```sh
curl -fsSL 'https://journals.plos.org/plosone/article/file?type=supplementary&id=info:doi/10.1371/journal.pone.0140119.s002' \
  | python3 scripts/analyze_vessel_study.py -
```

The benchmark fits only on earlier cases for which the target was already observable. Its primary comparison uses the same matched examples per set of features and reports insufficient overlap. The public forecast requires prospectively validated improvement on withheld pod tracks before using any of these predictors.
