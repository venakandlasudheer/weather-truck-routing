import type { Analysis, HeatmapData, Place, TripRequest } from "./types";

const API_BASE = import.meta.env.VITE_API_BASE ?? "";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly code: string,
    readonly fields?: Record<string, string[] | string>,
  ) {
    super(message);
  }
}

export function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, init);
  } catch (error) {
    if (isAbort(error)) throw error;
    throw new ApiError("Can't reach the server. Check your connection and try again.", "network");
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const err = body?.error;
    throw new ApiError(err?.message ?? `Request failed (${response.status}).`, err?.code ?? "http_error", err?.fields);
  }
  return body as T;
}

const post = <T>(path: string, payload: unknown, signal?: AbortSignal) =>
  request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });

export async function searchPlaces(query: string, signal?: AbortSignal): Promise<Place[]> {
  const data = await request<{ results: Place[] }>(`/api/geocode/?q=${encodeURIComponent(query)}`, { signal });
  return data.results;
}

export const analyzeTrip = (trip: TripRequest, signal?: AbortSignal) => post<Analysis>("/api/analyze/", trip, signal);

export const fetchHeatmap = (
  req: { points: [number, number][]; departure: string; load_weight_lb: number; weather_mode: TripRequest["weather_mode"] },
  signal?: AbortSignal,
) => post<HeatmapData>("/api/heatmap/", req, signal);
