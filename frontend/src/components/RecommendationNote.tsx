import type { Recommendation } from "../types";

interface Props {
  recommendation: Recommendation;
  warnings: string[];
}

export function RecommendationNote({ recommendation, warnings }: Props) {
  return (
    <aside className={`rec-note${recommendation.blocked ? " blocked" : ""}`} aria-labelledby="rec-title">
      <h3 id="rec-title">Recommendation logic</h3>
      <p><strong>{recommendation.headline}</strong></p>
      {recommendation.reasons.map((reason) => (
        <p key={reason}>{reason}</p>
      ))}
      <p>
        Routes are ranked by fewest Severe miles, then fewest High miles, then lowest average risk, then shortest drive time.
        A route that crosses a No Travel stretch is always ranked last.
      </p>
      {warnings.map((w) => (
        <p key={w} className="warning">{w}</p>
      ))}
    </aside>
  );
}
