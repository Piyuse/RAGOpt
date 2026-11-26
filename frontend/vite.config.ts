import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const target = process.env.RAGOPT_API_URL ?? "http://127.0.0.1:8000";
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy: { "/api": target, "/docs": target, "/openapi.json": target } },
  preview: { proxy: { "/api": target, "/docs": target, "/openapi.json": target } },
});
