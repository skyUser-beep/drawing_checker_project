import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Development: `npm run dev` serves the UI on :5173 and forwards /api to the FastAPI server on :8000
// (start it with `python -m drawing_checker web`). Production: `npm run build` writes frontend/dist,
// which FastAPI serves itself, so only one process and one port are needed.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000" } },
  build: { outDir: "dist", sourcemap: false },
});
