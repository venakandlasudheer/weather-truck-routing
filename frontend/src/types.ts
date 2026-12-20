/** Mirrors the JSON returned by the Django API (see backend/planner/services/analysis.py). */

export type Level = 0 | 1 | 2 | 3 | 4;
export type LevelKey = "LOW" | "MODERATE" | "HIGH" | "SEVERE" | "NO_TRAVEL";

export interface Place {
  lat: number;
  lon: number;
  label: string;
}

export interface TripRequest {
  origin: Place;
  destination: Place;
  departure: string; // ISO-8601 instant
  load_weight_lb: number;
  interval_miles: 10 | 25 | 50;
  weather_mode: "live" | "demo"; // "demo" = built-in simulated storm, for walkthroughs
}

export interface Checkpoint {
  index: number;
  mile: number;
  lat: number;
  lon: number;
  eta: string;
  level: Level;
  level_name: string;
  wind_mph: number;
  gust_mph: number;
  rain_in_hr: number;
  snow_in_hr: number;
  temp_f: number;
  drivers: string[];
  forecast_clamped: boolean;
}

export interface Segment {
  level: Level;
  coordinates: [number, number][]; // [lon, lat]
}

export interface WorstCheckpoint {
  mile: number;
  eta: string;
  level: Level;
  level_name: string;
  drivers: string[];
}

export interface RouteSummary {
  miles_by_level: Record<LevelKey, number>;
  avg_risk: number;
  max_level: Level;
  blocked: boolean;
  worst: WorstCheckpoint | null;
}

export interface Route {
  id: string;
  name: string;
  rank: number;
  recommended: boolean;
  fastest: boolean;
  distance_miles: number;
  duration_minutes: number;
  departure: string;
  arrival: string;
  summary: RouteSummary;
  segments: Segment[];
  checkpoints: Checkpoint[];
}

export interface Recommendation {
  route_id: string;
  blocked: boolean;
  headline: string;
  reasons: string[];
}

export interface Analysis {
  meta: { departure: string; interval_miles: number; load_weight_lb: number; weather_mode: "live" | "demo"; warnings: string[] };
  origin: Place;
  destination: Place;
  routes: Route[]; // already sorted best-first
  recommendation: Recommendation;
  corridor: [number, number][]; // [lat, lon] sample points for the heatmap
}

export interface HeatmapPoint {
  lat: number;
  lon: number;
  level: Level[]; // one entry per forecast hour
  wind: number[];
  rain: number[];
  snow: number[];
}

export interface HeatmapData {
  start: string; // ISO instant of hour 0
  hours: number; // 49 -> offsets 0..48
  source: string; // "open-meteo", "met.no" (backup source) or "demo" (simulated storm)
  points: HeatmapPoint[];
}
