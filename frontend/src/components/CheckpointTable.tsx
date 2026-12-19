import type { CSSProperties } from "react";
import { formatFullTime } from "../lib/format";
import { levelInfo } from "../lib/risk";
import type { Checkpoint } from "../types";

interface Props {
  routeName: string;
  checkpoints: Checkpoint[];
  onFocus: (checkpoint: Checkpoint) => void;
}

export function CheckpointTable({ routeName, checkpoints, onFocus }: Props) {
  return (
    <section className="table-card" aria-labelledby="cp-title">
      <div className="table-head">
        <h3 id="cp-title" className="eyebrow">{routeName} checkpoint conditions · forecast at arrival</h3>
        <p className="hint">Each row uses the forecast for the hour the truck is expected to reach that checkpoint. Select a distance to find it on the map.</p>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col">Distance</th>
              <th scope="col">ETA</th>
              <th scope="col">Wind</th>
              <th scope="col">Rain</th>
              <th scope="col">Snow</th>
              <th scope="col">Risk</th>
            </tr>
          </thead>
          <tbody>
            {checkpoints.map((cp) => {
              const level = levelInfo(cp.level);
              return (
                <tr key={cp.index}>
                  <th scope="row">
                    <button type="button" className="link" onClick={() => onFocus(cp)}>
                      {cp.mile.toFixed(1)} mi
                    </button>
                  </th>
                  <td>{formatFullTime(cp.eta)}</td>
                  <td title={`Gusts ${cp.gust_mph} mph`}>{cp.wind_mph} mph</td>
                  <td>{cp.rain_in_hr.toFixed(2)} in/hr</td>
                  <td>{cp.snow_in_hr.toFixed(2)} in/hr</td>
                  <td>
                    <span className="chip" style={{ "--c": level.color } as CSSProperties}>{level.label}</span>
                    {cp.drivers.length > 0 && <span className="driver">{cp.drivers.join(", ")}</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
