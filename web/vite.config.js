import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The Python spectator serves this build verbatim: same origin, no dev
// server in the judge path. Output lands in spectator/app/ so a plain
// `python -m gateway.spectator` run works with no Node step.
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../spectator/app", emptyOutDir: true, assetsDir: "assets" },
});
