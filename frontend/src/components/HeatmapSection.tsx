import { formatFullTime } from "../lib/format";
import type { HeatmapData } from "../types";

export type HeatStatus = "idle" | "loading" | "ready" | "error";

interface Props {
  status: HeatStatus;
  heatmap: HeatmapData | null;
  enabled: boolean;
  onEnabled: (enabled: boolean) => void;
  hour: number;
  onHour: (hour: number) => void;
  onRetry: () => void;
}

export function HeatmapSection({ status, heatmap, enabled, onEnabled, hour, onHour, onRetry }: Props) {
  const max = (heatmap?.hours ?? 49) - 1;
  const when = heatmap ? formatFullTime(new Date(Date.parse(heatmap.start) + hour * 3_600_000).toISOString()) : "";
  const live = status === "ready" && enabled;

  return (
    <section className="heat-section" aria-labelledby="heat-title">
      <div className="section-head">
        <div>
          <h3 id="heat-title">Weather-risk corridor heatmap</h3>
          <p className="sub">
            Shading shows forecast weather risk for your load around the routes. Drag the slider to see how it changes in the 48 hours after departure.
          </p>
        </div>
        {status === "ready" && <div className="heat-value" aria-live="polite">+{hour}h</div>}
      </div>

      {status === "loading" && <p className="status-line">Loading the 48-hour forecast along the corridor…</p>}
      {status === "error" && (
        <p className="status-line">
          The forecast heatmap couldn't load.{" "}
          <button type="button" className="link" onClick={onRetry}>Try again</button>
        </p>
      )}

      {status === "ready" && heatmap?.source === "demo" && (
        <p className="status-line">Demo mode: this heatmap shows a simulated storm, not a real forecast.</p>
      )}
      {status === "ready" && heatmap?.source === "met.no" && (
        <p className="status-line">Backup forecast source (MET Norway) in use: the main weather service is over its free quota.</p>
      )}

      {status === "ready" && (
        <>
          <input
            type="range"
            min={0}
            max={max}
            step={1}
            value={hour}
            disabled={!enabled}
            onChange={(e) => onHour(Number(e.target.value))}
            aria-label="Hours after departure"
            aria-valuetext={`${hour} hours after departure, ${when}`}
          />
          <div className="ticks" aria-hidden="true">
            <span>Departure</span>
            <span>+24 hours</span>
            <span>+48 hours</span>
          </div>
          <div className="heat-meta">
            <label className="switch">
              <input type="checkbox" checked={enabled} onChange={(e) => onEnabled(e.target.checked)} />
              <span>Show heatmap on map</span>
            </label>
            {live && <span className="heat-when">{when}</span>}
            <span className="ramp-wrap">
              Lighter
              <i className="ramp" aria-hidden="true" />
              Heavier weather risk
            </span>
          </div>
        </>
      )}
    </section>
  );
}
