import { defineConfig } from "@playwright/test";
export default defineConfig({
  testMatch: "desktop.spec.ts",
  use: {
    channel: "chrome",
    baseURL: "http://127.0.0.1:4176",
    viewport: { width: 1440, height: 900 },
  },
  webServer: {
    command: "npm run preview -- --port 4176 --strictPort",
    url: "http://127.0.0.1:4176",
    reuseExistingServer: false,
  },
});
