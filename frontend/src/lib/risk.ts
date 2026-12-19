import type { Level, LevelKey } from "../types";

/** Single source of truth for risk colours. main.tsx exposes them to CSS as --risk-0 ... --risk-4. */
export const LEVELS: readonly { id: Level; key: LevelKey; label: string; short: string; color: string }[] = [
  { id: 0, key: "LOW", label: "Low", short: "Low", color: "#3E9E6B" },
  { id: 1, key: "MODERATE", label: "Moderate", short: "Mod.", color: "#D9A12C" },
  { id: 2, key: "HIGH", label: "High", short: "High", color: "#E07B2E" },
  { id: 3, key: "SEVERE", label: "Severe", short: "Severe", color: "#D04A45" },
  { id: 4, key: "NO_TRAVEL", label: "No Travel", short: "No travel", color: "#8B2C4F" },
];

export const UNSELECTED_ROUTE_COLOR = "#8FA3A8";

export const levelInfo = (level: Level) => LEVELS[level];
