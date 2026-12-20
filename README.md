# Weather-aware truck routing

A React + Django app that helps a truck driver pick the safest of three routes, based on the **forecast weather at the time the truck will actually be there**, the **load weight**, and **travel time**.

- **Live app:** https://weather-aware-truck-routing-e081.onrender.com
- **Walkthrough (Loom):** https://www.loom.com/share/dbb5a8e991f34772838e1d85637f5156

## What it does

1. Enter origin, destination, departure date/time and load weight.
2. The backend gets **three distinct routes** from Mapbox Directions.
3. Each route is cut into checkpoints every **10 / 25 / 50 miles** (your choice). Each checkpoint gets an **ETA**, and the **hourly forecast for that hour** is looked up at that place.
4. Each checkpoint is classified Low / Moderate / High / Severe / No Travel using the wind, rain and snow thresholds and the load rules from the brief.
5. Routes are ranked and one is recommended, with a plain-language reason.
6. The map shows all routes (the selected one is drawn in risk colours), checkpoint markers with popups, and a **weather heatmap with a 0 to 48 hour slider**.

## Run it locally

You need Python 3.11+, Node 20+ and a free [Mapbox](https://account.mapbox.com/) public token (Account → Tokens → default public token).

```bash
# 1. Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then set MAPBOX_TOKEN=pk....
python manage.py runserver      # http://localhost:8000

# 2. Frontend (new terminal)
cd frontend
npm install
npm run dev                     # http://localhost:5173  (proxies /api to :8000)
```

Weather comes from [Open-Meteo](https://open-meteo.com/), which needs **no API key**. The basemap uses OpenFreeMap tiles, also keyless (override with `VITE_MAP_STYLE`).

Tests: `cd backend && python manage.py test` (95 tests, no network needed). Type-check the UI: `cd frontend && npm run typecheck`.

## Deploy

One Docker service serves both the API and the built React app (WhiteNoise), so there is nothing to wire together.

- **Render:** push to GitHub → New → Blueprint → pick the repo (`render.yaml` is included) → set `MAPBOX_TOKEN` in the dashboard.
- Any Docker host works the same way: `docker build -t trucks . && docker run -p 8000:8000 -e MAPBOX_TOKEN=pk... -e DJANGO_SECRET_KEY=... trucks`.

## Architecture

```
React (Vite, TypeScript, MapLibre GL)
   │  POST /api/analyze     routes + checkpoints + risk + recommendation
   │  POST /api/heatmap     49 hourly risk values for ~170-220 corridor points
   │  GET  /api/geocode     place autocomplete
   ▼
Django + DRF (stateless: no database)
   services/route_finder  3 distinct routes (Mapbox alternatives, detour fallback)
   services/geometry      distance/time along the polyline, checkpoints, simplification
   services/weather       Open-Meteo: batched, parallel, cached
   services/risk          thresholds, load rules, aggregation, ranking   ← pure, fully unit-tested
   services/analysis      orchestration
   services/corridor + heatmap
```

**Why the heatmap is a separate request.** `/analyze` returns as soon as routes and checkpoint risk are ready, so results appear quickly. The frontend then requests `/heatmap`, which returns all 49 hours for every corridor point **in one payload** (roughly 150 KB raw, far smaller gzipped). Dragging the slider therefore never touches the network: it swaps one number per point and updates one MapLibre source. The slider state lives in `MapSection`, so scrubbing re-renders only the map and the slider, not the rest of the page.

## Weather and risk logic

**ETA-based sampling.** Each route's polyline gets cumulative miles and cumulative seconds. Mapbox's per-segment durations are used when they line up with the geometry (so slow urban stretches take longer than highway); otherwise time is proportional to distance. A checkpoint's ETA is `departure + interpolated seconds`, and the forecast is read for the **nearest hour to that ETA**, not to departure. A 1,000-mile trip can meet very different weather at hour 3 and hour 15.

**Classification.** Each checkpoint takes the worst of wind, rain and snow, then the load rules can only raise it:

| Rule from the brief | Implementation |
|---|---|
| ≥ 55 mph → No Travel for any load | wind scale (inclusive) and load rule |
| 45–54 mph and load > 30,000 lb → No Travel | `risk._load_rule` |
| 35–44 mph and load > 40,000 lb → Severe | `risk._load_rule` (raises to at least Severe) |

**Boundary decisions** (the brief's ranges overlap on their edges, e.g. rain "0.10–0.25" and "0.25–0.50"):
- A band's lower bound belongs to the **higher** band (0.25 in/hr rain is High). This errs toward caution.
- "No Travel" follows the brief's own operators: wind `≥ 55`, rain `> 1.00`, snow `> 3.0` (so exactly 1.00 in/hr is Severe).
- Wind uses **sustained** speed (`wind_speed_10m`). Gusts are fetched and shown in popups but don't drive the level. Switching to gusts is a one-line change in `analysis.py`, and would make every result more conservative.
- Rain is `rain + showers`; snow is Open-Meteo's `snowfall` in inches of snow per hour.

**Miles per risk level.** Each checkpoint "owns" the stretch halfway to its neighbours, so miles by level always sum to the route length. Average risk is the mile-weighted mean of the 0–4 level.

**Recommendation order**, exactly as the brief lists it: fewest Severe miles → fewest High miles → lowest average risk → shortest time. Two additions, both documented in `risk.py`:
- A route containing any **No Travel** stretch sorts after every route without one, because it can't legally be driven as planned. If every route is blocked the UI says so and suggests the heatmap for finding a clearer window.
- Exposure differences under 1 mile (`RANK_TOLERANCE_MILES`) count as ties and fall through to the next criterion, so float noise can't decide a recommendation.

The UI also states **why** a route won ("Route B has fewer Severe miles than Route A (0 mi vs 42 mi)") and the **trade-off** in time versus the fastest route.

## Getting three routes

Mapbox returns up to two alternatives. When a corridor has one obvious highway it may return fewer, so `route_finder` forces variety: it routes through a waypoint offset to either side of the main route's midpoint, then keeps only candidates that share under 90% of their path with an existing route and aren't more than 1.75× slower. This is capped at 4 extra requests to protect the free quota. If fewer than three distinct routes exist, the UI says so rather than padding the list.

## Performance notes

- Open-Meteo is called **once per analysis** for all checkpoints of all routes (50 locations per request, at most 2 requests in flight), then cached in-process for 30 minutes keyed by 0.01° grid cell and date window. Overlapping alternatives share cache entries.
- Route display geometry is simplified (Douglas–Peucker, ~45 m) and cut into runs of equal risk, so the map draws a few thousand vertices rather than tens of thousands.
- A synthetic 3,500-mile trip with 30,000-vertex routes and 10-mile checkpoints analyses in about 1.5 s of server compute, excluding upstream calls.
- The heatmap is a GPU `heatmap` layer, and only points with non-zero risk are sent to it.
- API responses are gzipped; the API is rate limited (`API_RATE_LIMIT`, default 120/min per IP) to protect the Mapbox/Open-Meteo quotas of a public demo.

## Assumptions and limitations

- **Car routing, truck adjustment.** Mapbox's `driving` profile is not truck-aware (no height/weight/hazmat restrictions). ETAs are multiplied by `TRUCK_DURATION_FACTOR` (default 1.10) because trucks are slower than cars. A production version would use a truck router (HERE, TomTom, ORS `driving-hgv`) and add hours-of-service breaks. ETAs here assume continuous driving.
- **Time zone.** Departure is interpreted in the **browser's** time zone and all times are displayed in it, with a note in the form. Using the origin's time zone would need a time-zone lookup.
- **Forecast horizon.** Open-Meteo forecasts reach about 16 days; departures are limited to 14 days ahead. If a long trip's ETA passes the end of the data, the nearest available hour is used and a warning is shown.
- **Heatmap time axis.** The 0–48 h slider counts from **departure**, and the heatmap uses the **same load weight** as the trip, so its colours match the checkpoint risks.
- The heatmap grid is coarse (~40 mi along the route, with samples ~12 mi either side, capped at 220 points), a deliberate trade-off between smoothness and forecast API calls.
- **Open-Meteo free-tier quota.** The free API limits each IP address to roughly 600 calls a minute, 5,000 an hour and 10,000 a day, and counts every location as a call. A typical long trip uses about 95 calls for checkpoints plus about 170 for the heatmap, and repeats of the same trip are served from cache. Hosting platforms share IP addresses, so other apps on the same host can use up the quota. When Open-Meteo refuses (quota or outage), the app **automatically switches to MET Norway's free forecast API** (`weather.py`) and says so in the UI. The backup is less precise: it has no snowfall (snow is estimated from air temperature, 10:1), no gusts, and needs one request per location. After a quota error the primary source is skipped for 10 minutes, and backup data is cached for 10 minutes so the primary is retried soon. Disable with `WEATHER_FALLBACK=0`, and set `METNO_USER_AGENT` to your own repo URL or email, which MET Norway requires. A paid Open-Meteo plan (`OPEN_METEO_API_KEY`, `OPEN_METEO_URL=https://customer-api.open-meteo.com/v1/forecast`) is the other way out.
- **Diagnosing a deployment.** `GET /api/health/weather/` makes one real Open-Meteo request and returns `{ok, message, elapsed_ms}`, which shows whether the host's IP is being rate-limited (the app keeps working through the backup source either way).
- Route names are letters; naming routes by the highways they use would need turn-by-turn steps.
- Open-Meteo's free tier is for non-commercial use.

## API

`POST /api/analyze/`
```json
{ "origin": {"lat": 32.78, "lon": -96.80, "label": "Dallas, TX"},
  "destination": {"lat": 39.74, "lon": -104.99, "label": "Denver, CO"},
  "departure": "2026-12-20T14:00:00Z", "load_weight_lb": 42000, "interval_miles": 25 }
```
Returns `routes` (sorted best-first, each with `summary`, `segments`, `checkpoints`), `recommendation`, `meta.warnings` and `corridor`. Errors use one shape: `{"error": {"code", "message", "fields"?}}` with 400 (validation), 422 (no route), 502 (upstream failure) or 503 (token missing).

`POST /api/heatmap/` takes `{points: [[lat, lon], …] (max 400), departure, load_weight_lb}` and returns `{start, hours: 49, points: [{lat, lon, level[49], wind[49], rain[49], snow[49]}]}`.

`GET /api/geocode/?q=dallas` returns `{results: [{label, lat, lon}]}`.

## Tests

The suite covers every boundary in the risk table and each load rule; ranking priority and tie handling; ETA interpolation and that weather is sampled at the ETA (a time-boxed storm is hit only by a truck that arrives during it); route diversity logic (duplicates dropped, detour fallback, quota cap); Open-Meteo batching, caching, unit parameters and error mapping; and the API contract including validation and error statuses. I also checked that the tests fail when rules are deliberately broken (load-rule thresholds, boundary operators, ranking order, sampling at departure instead of ETA).

## Demo mode (simulated storm)

Live weather can't be summoned on demand, so a reviewer might only ever see a calm, all-green forecast. Ticking **Simulate a storm (demo)** replaces the forecast with a deterministic, built-in storm system (`services/demo_weather.py`): gale-force wind over the Texas Panhandle, a snow band over Kansas, a rain band near Lubbock, and mountain snow near Denver, each moving and fading over time. On a **Dallas → Denver** trip it exercises every risk band, the 30,000 and 40,000 lb load rules, and recommends a route that is *not* the fastest. It is off by default, makes no weather API calls, and is labelled everywhere it appears ("Demo weather" chip, heatmap note, warning). The tests check that every band is reachable and that heavier loads make the same storm worse.

## Walkthrough outline (5–10 min)

1. **Demo (2 min):** the example trip; the recommendation and its reason; compare the three cards; click a route on the map; open a checkpoint popup.
2. **Heatmap (1 min):** drag the slider and show the storm moving, matching the checkpoint risks. Use demo mode if the live forecast is calm.
3. **Logic (3 min):** ETA-based sampling (`geometry.py`, `analysis.py`), then `risk.py`: thresholds, load rules, ranking, and the judgment calls above.
4. **Engineering (2 min):** batching and caching, the heatmap payload design, the tests.
5. **Limits and next steps (1 min):** truck-aware routing, hours-of-service, origin time zone.
