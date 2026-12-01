import { defineConfig } from "vite";
import tailwind from "@tailwindcss/vite";
export default defineConfig({
  base: "./",
  plugins: [tailwind()],
  build: {
    assetsDir: "console-assets",
    outDir: "../web/desktop",
    emptyOutDir: true,
  },
});
