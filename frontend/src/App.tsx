import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, analyzeTrip, fetchHeatmap, isAbort } from "./api";
import { CheckpointTable } from "./components/CheckpointTable";
import type { HeatStatus } from "./components/HeatmapSection";
import { Hero, PageFooter, TopBar } from "./components/Layout";
import { MapSection } from "./components/MapSection";
import type { MapFocus } from "./components/MapView";
import { RecommendationNote } from "./components/RecommendationNote";
import { RouteCard, RouteStats } from "./components/RouteCard";
import { TripForm } from "./components/TripForm";
import type { Analysis, Checkpoint, HeatmapData, TripRequest } from "./types";

type Phase = { name: "idle" } | { name: "loading" } | { name: "error"; message: string } | { name: "ready" };

export default function App() {
  const [phase, setPhase] = useState<Phase>({ name: "idle" });
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [heatStatus, setHeatStatus] = useState<HeatStatus>("idle");
  const [heatmap, setHeatmap] = useState<HeatmapData | null>(null);
  const [focus, setFocus] = useState<MapFocus | null>(null);

  const controller = useRef<AbortController | null>(null);
  const lastTrip = useRef<{ trip: TripRequest; analysis: Analysis } | null>(null);
  const resultsRef = useRef<HTMLElement>(null);

  // On narrow screens the results sit below the form, so bring them into view when a search starts.
  useEffect(() => {
    if (phase.name === "loading" && window.matchMedia("(max-width: 1000px)").matches) {
      resultsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [phase.name]);

  const loadHeatmap = useCallback(async (trip: TripRequest, result: Analysis, signal: AbortSignal) => {
    setHeatStatus("loading");
    try {
      const data = await fetchHeatmap(
        { points: result.corridor, departure: trip.departure, load_weight_lb: trip.load_weight_lb, weather_mode: trip.weather_mode },
        signal,
      );
      setHeatmap(data);
      setHeatStatus("ready");
    } catch (e) {
      if (!isAbort(e)) setHeatStatus("error");
    }
  }, []);

  const run = useCallback(
    async (trip: TripRequest) => {
      controller.current?.abort(); // a newer search supersedes any in-flight one
      const ctl = new AbortController();
      controller.current = ctl;

      setPhase({ name: "loading" });
      setAnalysis(null);
      setSelectedId(null);
      setHeatmap(null);
      setHeatStatus("idle");

      try {
        const result = await analyzeTrip(trip, ctl.signal);
        lastTrip.current = { trip, analysis: result };
        setAnalysis(result);
        setSelectedId(result.recommendation.route_id);
        setPhase({ name: "ready" });
        void loadHeatmap(trip, result, ctl.signal);
      } catch (e) {
        if (isAbort(e)) return;
        setPhase({ name: "error", message: e instanceof ApiError ? e.message : "Something went wrong. Please try again." });
      }
    },
    [loadHeatmap],
  );

  const retryHeatmap = useCallback(() => {
    const last = lastTrip.current;
    if (last && controller.current) void loadHeatmap(last.trip, last.analysis, controller.current.signal);
  }, [loadHeatmap]);

  const focusCheckpoint = useCallback(
    (cp: Checkpoint) => setFocus((f) => ({ lon: cp.lon, lat: cp.lat, seq: (f?.seq ?? 0) + 1 })),
    [],
  );

  const selected = analysis?.routes.find((r) => r.id === selectedId) ?? null;

  return (
    <div className="page">
      <TopBar />
      <main className="shell">
        <Hero />

        <div className="layout">
          <TripForm busy={phase.name === "loading"} onSubmit={run} />

          <section className="card intel-card" id="results" ref={resultsRef} aria-labelledby="intel-title" aria-live="polite">
            <div className="intel-head">
              <div>
                <p className="eyebrow">Route intelligence</p>
                <h2 id="intel-title">Route comparison</h2>
              </div>
              {phase.name === "ready" && analysis && (
                <span className="count-chip">{analysis.meta.weather_mode === "demo" && <b>Demo weather · </b>}{analysis.routes.length} {analysis.routes.length === 1 ? "option" : "options"} generated</span>
              )}
            </div>

            {phase.name === "idle" && (
              <p className="empty">
                Your route options will appear here, ranked by weather risk for your load and departure time. Fill in the trip, or use
                the example trip, to get started.
              </p>
            )}

            {phase.name === "loading" && (
              <div className="loading" role="status">
                <p>Finding routes and checking the forecast at every checkpoint…</p>
                <div className="skeleton-row">
                  <div className="skeleton" />
                  <div className="skeleton" />
                  <div className="skeleton" />
                </div>
              </div>
            )}

            {phase.name === "error" && (
              <div className="error" role="alert">
                <strong>Couldn't plan this trip.</strong>
                <p>{phase.message}</p>
              </div>
            )}

            {phase.name === "ready" && analysis && (
              <>
                <p className="headline">{analysis.recommendation.headline}</p>

                <ul className="option-grid">
                  {analysis.routes.map((route) => (
                    <li key={route.id}>
                      <RouteCard route={route} selected={route.id === selectedId} onSelect={() => setSelectedId(route.id)} />
                    </li>
                  ))}
                </ul>

                {selected && <RouteStats route={selected} />}

                <MapSection
                  analysis={analysis}
                  route={selected}
                  selectedId={selectedId}
                  onSelectRoute={setSelectedId}
                  heatStatus={heatStatus}
                  heatmap={heatmap}
                  onRetryHeatmap={retryHeatmap}
                  focus={focus}
                />

                {selected && <CheckpointTable key={selected.id} routeName={selected.name} checkpoints={selected.checkpoints} onFocus={focusCheckpoint} />}

                <RecommendationNote recommendation={analysis.recommendation} warnings={analysis.meta.warnings} />
              </>
            )}
          </section>
        </div>
      </main>
      <PageFooter />
    </div>
  );
}
