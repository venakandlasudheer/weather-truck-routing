import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { LEVELS } from "./lib/risk";
import "./styles.css";

// Risk colours live in lib/risk.ts (MapLibre needs them in JS); expose them to CSS as variables.
for (const level of LEVELS) {
  document.documentElement.style.setProperty(`--risk-${level.id}`, level.color);
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
