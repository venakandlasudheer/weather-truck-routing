import { useState } from "react";
import { formatFullTime } from "../lib/format";
import { LEVELS } from "../lib/risk";
import type { Analysis, HeatmapData, Route } from "../types";
import { HeatmapSection } from "./HeatmapSection";
import type { HeatStatus } from "./HeatmapSection";
import { MapView } from "./MapView";
import type { MapFocus } from "./MapView";

interface Props {
  analysis: Analysis;
  route: Route | null;
  selectedId: string | null;
  onSelectRoute: (id: string) => void;
  heatStatus: HeatStatus;
  heatmap: HeatmapData | null;
  onRetryHeatmap: () => void;
  focus: MapFocus | null;
}

/** Owns the slider state, so dragging it re-renders only the map and the slider, never the rest of the page. */
export function MapSection({ analysis, route, selectedId, onSelectRoute, heatStatus, heatmap, onRetryHeatmap, focus }: Props) {
  const [hour, setHour] = useState(0);
  const [enabled, setEnabled] = useState(true);

  return (
    <>
      <section className="map-section" aria-labelledby="map-title">
        <div className="section-head">
          <div>
            <h3 id="map-title">Route map &amp; weather checkpoints</h3>
            {route && (
              <p className="sub">
                {route.name} · {route.checkpoints.length} checkpoints · Arrives {formatFullTime(route.arrival)}
              </p>
            )}
          </div>
          <ul className="legend" aria-label="Risk colours">
            {LEVELS.map((l) => (
              <li key={l.key}>
                <i style={{ background: l.color }} aria-hidden="true" />
                {l.short}
              </li>
            ))}
          </ul>
        </div>
        <div className="map-card">
          <MapView
            analysis={analysis}
            selectedId={selectedId}
            onSelectRoute={onSelectRoute}
            heatmap={heatmap}
            heatVisible={enabled && heatStatus === "ready"}
            hour={hour}
            focus={focus}
          />
        </div>
      </section>

      <HeatmapSection
        status={heatStatus}
        heatmap={heatmap}
        enabled={enabled}
        onEnabled={setEnabled}
        hour={hour}
        onHour={setHour}
        onRetry={onRetryHeatmap}
      />
    </>
  );
}
