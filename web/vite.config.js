import { resolve } from "node:path";
import { defineConfig } from "vite";

export default defineConfig({
  // relative Pfade: läuft unter https://the78mole.github.io/vnbdigitaler/ und lokal
  base: "./",
  build: {
    rollupOptions: {
      input: {
        main: resolve(import.meta.dirname, "index.html"),
        api: resolve(import.meta.dirname, "api.html"),
      },
    },
  },
  test: {
    environment: "node",
    coverage: {
      provider: "v8",
      include: ["src/lookup.js"],
      reporter: ["text", "text-summary"],
    },
  },
});
