import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { resolve } from "node:path";

// Sitio estático (Cloudflare Pages). Dos páginas: inicio y política de datos.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    rollupOptions: {
      input: {
        main: resolve(__dirname, "index.html"),
        privacidad: resolve(__dirname, "privacidad.html"),
        "404": resolve(__dirname, "404.html"),
      },
    },
  },
});
