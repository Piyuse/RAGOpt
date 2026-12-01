import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const target = process.env.RAGOPT_API_URL ?? "http://127.0.0.1:8000";
const proxy = {
  // The API checks the browser's Origin against the incoming Host.
  "/api": { target, changeOrigin: false },
  "/docs": target,
  "/openapi.json": target,
};

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy },
  preview: { proxy },
});
