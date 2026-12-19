import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the Django API runs on :8000; in production Django serves this build itself.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://localhost:8000" } },
  build: { chunkSizeWarningLimit: 1500 }, // maplibre-gl is large by nature
});
