import { memo, useEffect, useMemo, useRef, useState } from "react";
import { LngLatBounds, Map as MapLibreMap, Marker, NavigationControl, Popup, setWorkerUrl } from "maplibre-gl";
import type { ExpressionSpecification, GeoJSONSource, PointLike } from "maplibre-gl";
import type { Feature, FeatureCollection, LineString, Point } from "geojson";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "maplibre-gl/dist/maplibre-gl.css";
import { formatEta } from "../lib/format";
import { LEVELS, UNSELECTED_ROUTE_COLOR, levelInfo } from "../lib/risk";
import type { Analysis, HeatmapData, Level } from "../types";

// MapLibre 6 loads its web worker by URL at runtime, which bundlers can't see: emit it as an asset and point at it.
setWorkerUrl(workerUrl);

const MAP_STYLE = import.meta.env.VITE_MAP_STYLE ?? "https://tiles.openfreemap.org/styles/positron";
const EMPTY: FeatureCollection = { type: "FeatureCollection", features: [] };

export interface MapFocus {
  lon: number;
  lat: number;
  seq: number; // changes on every request so the same checkpoint can be re-focused
}

interface Props {
  analysis: Analysis;
  selectedId: string | null;
  onSelectRoute: (id: string) => void;
  heatmap: HeatmapData | null;
  heatVisible: boolean;
  hour: number;
  focus: MapFocus | null;
}

const levelColor = (fallback: string) =>
  ["match", ["get", "level"], ...LEVELS.flatMap((l) => [l.id, l.color]), fallback] as unknown as ExpressionSpecification;

// --- GeoJSON builders (pure) -----------------------------------------------------

function routesToFeatures(analysis: Analysis | null, selectedId: string | null): FeatureCollection<LineString> {
  const features: Feature<LineString>[] = (analysis?.routes ?? []).flatMap((route) =>
    route.segments.map((segment) => ({
      type: "Feature" as const,
      properties: { routeId: route.id, level: segment.level, selected: route.id === selectedId },
      geometry: { type: "LineString" as const, coordinates: segment.coordinates },
    })),
  );
  return { type: "FeatureCollection", features };
}

function checkpointsToFeatures(analysis: Analysis | null, selectedId: string | null): FeatureCollection<Point> {
  const route = analysis?.routes.find((r) => r.id === selectedId);
  const features: Feature<Point>[] = (route?.checkpoints ?? []).map((cp) => ({
    type: "Feature",
    properties: {
      mile: Math.round(cp.mile),
      level: cp.level,
      eta: formatEta(cp.eta),
      wind: cp.wind_mph,
      gust: cp.gust_mph,
      rain: cp.rain_in_hr,
      snow: cp.snow_in_hr,
      temp: cp.temp_f,
      drivers: cp.drivers.join(", "),
    },
    geometry: { type: "Point", coordinates: [cp.lon, cp.lat] },
  }));
  return { type: "FeatureCollection", features };
}

/** Only points with some risk are emitted: Low contributes nothing to a heatmap anyway. */
function heatToFeatures(heatmap: HeatmapData | null, hour: number): FeatureCollection<Point> {
  const features: Feature<Point>[] = [];
  for (const p of heatmap?.points ?? []) {
    const level = p.level[hour];
    if (level > 0) {
      features.push({ type: "Feature", properties: { level }, geometry: { type: "Point", coordinates: [p.lon, p.lat] } });
    }
  }
  return { type: "FeatureCollection", features };
}

// --- DOM helpers -------------------------------------------------------------------

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className: string, text: string): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

/** Start and end markers are plain shapes (no letters) so they can't be confused with the "Route A/B/C" labels. */
function pin(className: string, label: string): HTMLElement {
  const node = el("div", `pin ${className}`, "");
  node.setAttribute("role", "img");
  node.setAttribute("aria-label", label);
  return node;
}

/** Small pill on each route so the grey lines can be told apart (and selected) without opening the list. */
function routeLabel(name: string, selected: boolean, onClick: () => void): HTMLElement {
  const node = el("button", `route-label${selected ? " selected" : ""}`, name);
  node.type = "button";
  node.setAttribute("aria-label", `Select ${name}`);
  node.addEventListener("click", (event) => {
    event.stopPropagation();
    onClick();
  });
  return node;
}

function popupContent(p: Record<string, string | number>): HTMLElement {
  const info = levelInfo(Number(p.level) as Level);
  const root = el("div", "popup", "");
  const head = el("div", "popup-head", `Mile ${p.mile}, ${p.eta}`);
  const chip = el("span", "chip", info.label);
  chip.style.setProperty("--c", info.color);
  root.append(head, chip);
  if (p.drivers) root.append(el("div", "popup-line", `Driven by ${p.drivers}`));
  root.append(
    el("div", "popup-line", `Wind ${p.wind} mph (gusts ${p.gust})`),
    el("div", "popup-line", `Rain ${Number(p.rain).toFixed(2)} in/hr, snow ${Number(p.snow).toFixed(2)} in/hr`),
    el("div", "popup-line", `${p.temp}°F`),
  );
  return root;
}

function setData(map: MapLibreMap, id: string, data: FeatureCollection) {
  (map.getSource(id) as GeoJSONSource | undefined)?.setData(data);
}

// --- Component ---------------------------------------------------------------------

export const MapView = memo(function MapView({ analysis, selectedId, onSelectRoute, heatmap, heatVisible, hour, focus }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const markers = useRef<Marker[]>([]);
  const labelMarkers = useRef<Marker[]>([]);
  const [ready, setReady] = useState(false);

  // Event handlers are registered once, so they read the latest callback through a ref.
  const onSelectRef = useRef(onSelectRoute);
  onSelectRef.current = onSelectRoute;

  const routesFC = useMemo(() => routesToFeatures(analysis, selectedId), [analysis, selectedId]);
  const checkpointsFC = useMemo(() => checkpointsToFeatures(analysis, selectedId), [analysis, selectedId]);
  const heatFC = useMemo(() => heatToFeatures(heatmap, hour), [heatmap, hour]);

  // Create the map once.
  useEffect(() => {
    const node = container.current;
    if (!node) return;
    const map = new MapLibreMap({
      container: node,
      style: MAP_STYLE,
      center: [-96, 38.5],
      zoom: 3.6,
      attributionControl: { compact: true },
    });
    mapRef.current = map;
    map.addControl(new NavigationControl({ showCompass: false }), "top-right");

    map.on("load", () => {
      // Put the heatmap under the basemap's labels so place names stay readable.
      const firstLabel = map.getStyle().layers.find((l) => l.type === "symbol")?.id;
      map.addSource("heat", { type: "geojson", data: EMPTY });
      map.addSource("routes", { type: "geojson", data: EMPTY });
      map.addSource("checkpoints", { type: "geojson", data: EMPTY });

      map.addLayer(
        {
          id: "heat",
          type: "heatmap",
          source: "heat",
          paint: {
            "heatmap-weight": ["interpolate", ["linear"], ["get", "level"], 0, 0, 1, 0.3, 2, 0.55, 3, 0.8, 4, 1],
            "heatmap-intensity": ["interpolate", ["linear"], ["zoom"], 3, 0.7, 9, 1.4],
            "heatmap-radius": ["interpolate", ["exponential", 2], ["zoom"], 3, 26, 6, 90, 9, 260],
            "heatmap-color": [
              "interpolate", ["linear"], ["heatmap-density"],
              0, "rgba(217,161,44,0)",
              0.12, "rgba(217,161,44,0.35)",
              0.35, "rgba(224,123,46,0.55)",
              0.65, "rgba(208,74,69,0.7)",
              1, "rgba(139,44,79,0.85)",
            ],
          },
        },
        firstLabel,
      );
      map.addLayer({
        id: "routes-unselected",
        type: "line",
        source: "routes",
        filter: ["!", ["get", "selected"]],
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": UNSELECTED_ROUTE_COLOR, "line-width": 5, "line-opacity": 0.8 },
      });
      map.addLayer({
        id: "routes-casing",
        type: "line",
        source: "routes",
        filter: ["get", "selected"],
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#FFFFFF", "line-width": 10 },
      });
      map.addLayer({
        id: "routes-selected",
        type: "line",
        source: "routes",
        filter: ["get", "selected"],
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": levelColor("#888888"), "line-width": 6 },
      });
      map.addLayer({
        id: "checkpoints",
        type: "circle",
        source: "checkpoints",
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 3, 3, 9, 6.5],
          "circle-color": levelColor("#888888"),
          "circle-stroke-color": "#FFFFFF",
          "circle-stroke-width": 1.6,
        },
      });
      setReady(true);
    });

    const hitBox = (p: { x: number; y: number }): [PointLike, PointLike] => [
      [p.x - 7, p.y - 7],
      [p.x + 7, p.y + 7],
    ];

    map.on("click", (e) => {
      const box = hitBox(e.point);
      const checkpoint = map.queryRenderedFeatures(box, { layers: ["checkpoints"] })[0];
      if (checkpoint?.geometry.type === "Point") {
        const [lon, lat] = checkpoint.geometry.coordinates;
        new Popup({ offset: 10, maxWidth: "260px" })
          .setLngLat([lon, lat])
          .setDOMContent(popupContent(checkpoint.properties as Record<string, string | number>))
          .addTo(map);
        return;
      }
      const route = map.queryRenderedFeatures(box, { layers: ["routes-unselected"] })[0];
      if (route) onSelectRef.current(String(route.properties.routeId));
    });

    map.on("mousemove", (e) => {
      const hit = map.getLayer("checkpoints")
        ? map.queryRenderedFeatures(hitBox(e.point), { layers: ["checkpoints", "routes-unselected"] }).length > 0
        : false;
      map.getCanvas().style.cursor = hit ? "pointer" : "";
    });

    const observer = new ResizeObserver(() => map.resize());
    observer.observe(node);

    return () => {
      observer.disconnect();
      markers.current.forEach((m) => m.remove());
      labelMarkers.current.forEach((m) => m.remove());
      markers.current = [];
      labelMarkers.current = [];
      map.remove();
      mapRef.current = null;
      setReady(false);
    };
  }, []);

  // Data -> map. Each source updates independently, so dragging the slider only touches "heat".
  useEffect(() => {
    if (ready && mapRef.current) setData(mapRef.current, "routes", routesFC);
  }, [ready, routesFC]);

  useEffect(() => {
    if (ready && mapRef.current) setData(mapRef.current, "checkpoints", checkpointsFC);
  }, [ready, checkpointsFC]);

  useEffect(() => {
    if (ready && mapRef.current) setData(mapRef.current, "heat", heatFC);
  }, [ready, heatFC]);

  useEffect(() => {
    if (ready && mapRef.current) mapRef.current.setLayoutProperty("heat", "visibility", heatVisible ? "visible" : "none");
  }, [ready, heatVisible]);

  // A and B pins, and zoom to fit whenever a new analysis arrives (not when only the selection changes).
  useEffect(() => {
    const map = mapRef.current;
    markers.current.forEach((m) => m.remove());
    markers.current = [];
    if (!ready || !map || !analysis) return;

    markers.current = [
      new Marker({ element: pin("pin-start", `Start: ${analysis.origin.label}`) }).setLngLat([analysis.origin.lon, analysis.origin.lat]).addTo(map),
      new Marker({ element: pin("pin-end", `Destination: ${analysis.destination.label}`) }).setLngLat([analysis.destination.lon, analysis.destination.lat]).addTo(map),
    ];

    const bounds = new LngLatBounds();
    analysis.routes.forEach((r) => r.segments.forEach((s) => s.coordinates.forEach((c) => bounds.extend(c))));
    if (!bounds.isEmpty()) map.fitBounds(bounds, { padding: 56, duration: 900, maxZoom: 11 });
  }, [ready, analysis]);

  // Route name pills at each route's midpoint; rebuilt when the selection changes so the active one is highlighted.
  useEffect(() => {
    const map = mapRef.current;
    labelMarkers.current.forEach((m) => m.remove());
    labelMarkers.current = [];
    if (!ready || !map || !analysis) return;
    labelMarkers.current = analysis.routes.map((route) => {
      const line = route.segments.flatMap((s) => s.coordinates);
      const mid = line[Math.floor(line.length / 2)];
      return new Marker({ element: routeLabel(route.name, route.id === selectedId, () => onSelectRef.current(route.id)) })
        .setLngLat(mid)
        .addTo(map);
    });
  }, [ready, analysis, selectedId]);

  useEffect(() => {
    if (ready && focus && mapRef.current) {
      const map = mapRef.current;
      map.easeTo({ center: [focus.lon, focus.lat], zoom: Math.max(map.getZoom(), 8), duration: 600 });
    }
  }, [ready, focus]);

  return <div ref={container} className="map" role="region" aria-label="Map of route options and weather" />;
});
