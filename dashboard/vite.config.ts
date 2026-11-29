import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import path from "node:path";

// Absolute base so the built assets resolve from FastAPI's static mount on any
// route. Dev: proxy /api and /media to cuadra-core (no CORS, same origin feel).
export default defineConfig({
  // Absolute base: deep links (/customers/123) must load /assets/index-*.js,
  // not /customers/assets/index-*.js. FastAPI's SPA fallback returns HTML for
  // unknown paths, which made a F5 on a detail page fail with a MIME error.
  base: "/",
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": path.resolve(__dirname, "./src") },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8321",
      "/media": "http://127.0.0.1:8321",
    },
  },
  build: {
    outDir: "../backend/cuadra/web_dashboard",
    emptyOutDir: true,
  },
});
