import { useState } from "react";
import type { FormEvent } from "react";
import { browserTimeZone, nextHour, toLocalInputValue } from "../lib/format";
import type { Place, TripRequest } from "../types";
import { ArrowIcon, ClockIcon, PinIcon, WeightIcon } from "./Icons";
import { PlaceInput } from "./PlaceInput";

const MAX_LOAD_LB = 150_000;
const MAX_DAYS_AHEAD = 14;
const INTERVALS = [10, 25, 50] as const;

const EXAMPLE = {
  origin: { lat: 32.7767, lon: -96.797, label: "Dallas, Texas, United States" },
  destination: { lat: 39.7392, lon: -104.9903, label: "Denver, Colorado, United States" },
  weight: "42000",
};

interface Props {
  busy: boolean;
  onSubmit: (trip: TripRequest) => void;
}

type Errors = Partial<Record<"origin" | "destination" | "departure" | "weight", string>>;

export function TripForm({ busy, onSubmit }: Props) {
  const [origin, setOrigin] = useState<Place | null>(null);
  const [destination, setDestination] = useState<Place | null>(null);
  const [departure, setDeparture] = useState(() => toLocalInputValue(nextHour()));
  const [weight, setWeight] = useState("");
  const [interval, setInterval] = useState<TripRequest["interval_miles"]>(25);
  const [demo, setDemo] = useState(false);
  const [errors, setErrors] = useState<Errors>({});

  const validate = (): Errors => {
    const found: Errors = {};
    if (!origin) found.origin = "Choose a starting place from the suggestions.";
    if (!destination) found.destination = "Choose a destination from the suggestions.";
    const when = new Date(departure);
    const now = Date.now();
    if (Number.isNaN(when.getTime())) found.departure = "Enter a departure date and time.";
    else if (when.getTime() < now - 60 * 60 * 1000) found.departure = "That time has already passed.";
    else if (when.getTime() > now + MAX_DAYS_AHEAD * 86_400_000) found.departure = `Forecasts reach about ${MAX_DAYS_AHEAD} days ahead.`;
    const lb = Number(weight);
    if (!weight || !Number.isFinite(lb) || lb <= 0) found.weight = "Enter the load weight in pounds.";
    else if (lb > MAX_LOAD_LB) found.weight = `Load weight can't exceed ${MAX_LOAD_LB.toLocaleString()} lb.`;
    return found;
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validate();
    setErrors(found);
    if (Object.keys(found).length || !origin || !destination) return;
    onSubmit({
      origin,
      destination,
      departure: new Date(departure).toISOString(),
      load_weight_lb: Number(weight),
      interval_miles: interval,
      weather_mode: demo ? "demo" : "live",
    });
  };

  const fillExample = () => {
    setOrigin(EXAMPLE.origin);
    setDestination(EXAMPLE.destination);
    setWeight(EXAMPLE.weight);
    setDeparture(toLocalInputValue(nextHour()));
    setErrors({});
  };

  return (
    <section className="card config-card" aria-labelledby="config-title">
      <p className="eyebrow">Trip configuration</p>
      <h2 id="config-title">Plan your journey</h2>
      <p className="sub">Enter trip details to generate three route options.</p>

      <form className="trip-form" onSubmit={submit} noValidate>
        <PlaceInput label="Origin" placeholder="City or address" icon={<PinIcon />} value={origin} onChange={setOrigin} error={errors.origin} />
        <PlaceInput label="Destination" placeholder="City or address" icon={<PinIcon />} value={destination} onChange={setDestination} error={errors.destination} />

        <div className="field">
          <label htmlFor="departure">Departure date &amp; time</label>
          <div className="combo">
            <span className="lead-icon"><ClockIcon /></span>
            <input
              id="departure"
              className="with-icon"
              type="datetime-local"
              value={departure}
              onChange={(e) => setDeparture(e.target.value)}
              aria-invalid={errors.departure ? true : undefined}
              aria-describedby="tz-note"
            />
          </div>
          {errors.departure ? <p className="field-error" role="alert">{errors.departure}</p> : <p id="tz-note" className="hint">Your browser's time zone ({browserTimeZone})</p>}
        </div>

        <div className="field">
          <label htmlFor="weight">Load weight (lb)</label>
          <div className="combo">
            <span className="lead-icon"><WeightIcon /></span>
            <input
              id="weight"
              className="with-icon"
              type="number"
              inputMode="numeric"
              min={1}
              max={MAX_LOAD_LB}
              step={500}
              placeholder="42000"
              value={weight}
              onChange={(e) => setWeight(e.target.value)}
              aria-invalid={errors.weight ? true : undefined}
            />
          </div>
          {errors.weight && <p className="field-error" role="alert">{errors.weight}</p>}
        </div>

        <fieldset className="segmented">
          <legend>Weather checkpoint interval</legend>
          <div>
            {INTERVALS.map((miles) => (
              <label key={miles} className={interval === miles ? "on" : undefined}>
                <input type="radio" name="interval" value={miles} checked={interval === miles} onChange={() => setInterval(miles)} />
                {miles} mi
              </label>
            ))}
          </div>
        </fieldset>

        <div className="demo-toggle">
          <label className="switch">
            <input type="checkbox" checked={demo} onChange={(e) => setDemo(e.target.checked)} />
            <span>Simulate a storm (demo)</span>
          </label>
          <p className="hint">
            Replaces the live forecast with a built-in storm over Texas, Kansas and Colorado so every risk level can be shown.
            Use Dallas to Denver. Results are labelled as demo weather.
          </p>
        </div>

        <button type="submit" className="primary" disabled={busy}>
          {busy ? "Checking routes…" : <>Generate route options <ArrowIcon /></>}
        </button>
        <button type="button" className="text-link" onClick={fillExample} disabled={busy}>
          Fill in an example trip
        </button>
      </form>

      <p className="card-foot">Routing: Mapbox · Weather: Open-Meteo</p>
    </section>
  );
}
