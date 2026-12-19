import { formatDuration, formatEta } from "../lib/format";
import { LEVELS } from "../lib/risk";
import type { Route } from "../types";

interface Props {
  route: Route;
  selected: boolean;
  onSelect: () => void;
}

/** Stacked bar: share of the route's miles at each risk level. */
export function ExposureBar({ route }: { route: Route }) {
  const miles = route.summary.miles_by_level;
  const total = LEVELS.reduce((sum, l) => sum + miles[l.key], 0) || 1;
  const present = LEVELS.filter((l) => miles[l.key] >= 0.5);
  const description = present.map((l) => `${l.label} ${Math.round(miles[l.key])} miles`).join(", ");
  return (
    <div className="exposure" role="img" aria-label={`Miles by weather risk: ${description}`}>
      {present.map((l) => (
        <span key={l.key} style={{ flexGrow: miles[l.key] / total, background: l.color }} />
      ))}
    </div>
  );
}

export function RouteCard({ route, selected, onSelect }: Props) {
  const { blocked, avg_risk } = route.summary;
  return (
    <button type="button" className={`option-card${selected ? " selected" : ""}`} aria-pressed={selected} onClick={onSelect}>
      <span className="option-top">
        <span className="eyebrow">Option {route.rank}</span>
        <span className="tags">
          {route.recommended && <span className="tag good">Recommended</span>}
          {route.fastest && <span className="tag">Fastest</span>}
          {blocked && <span className="tag bad">No Travel</span>}
        </span>
      </span>
      <strong className="option-name">{route.name}</strong>

      <dl className="option-stats">
        <div>
          <dd>{route.distance_miles.toLocaleString(undefined, { maximumFractionDigits: 1 })}</dd>
          <dt>miles</dt>
        </div>
        <div>
          <dd>{formatDuration(route.duration_minutes)}</dd>
          <dt>drive time</dt>
        </div>
      </dl>

      <ExposureBar route={route} />
      <span className="option-foot">Average risk score {avg_risk.toFixed(2)} /4</span>
      <span className="option-foot">Arrives {formatEta(route.arrival)}</span>
    </button>
  );
}

/** Four summary tiles for the selected route. */
export function RouteStats({ route }: { route: Route }) {
  const m = route.summary.miles_by_level;
  const tiles = [
    { label: "No-travel miles", value: `${Math.round(m.NO_TRAVEL)} mi` },
    { label: "Severe miles", value: `${Math.round(m.SEVERE)} mi` },
    { label: "High miles", value: `${Math.round(m.HIGH)} mi` },
    { label: "Avg. risk score", value: `${route.summary.avg_risk.toFixed(2)}/4` },
  ];
  return (
    <dl className="stat-tiles" aria-label={`${route.name} weather exposure`}>
      {tiles.map((t) => (
        <div key={t.label}>
          <dt>{t.label}</dt>
          <dd>{t.value}</dd>
        </div>
      ))}
    </dl>
  );
}
