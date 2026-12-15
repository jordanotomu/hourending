import { defineConfig } from "@playwright/test";

// On a laptop with Chrome installed, `CHANNEL=chrome npm test` avoids downloading a browser.
const channel = process.env.CHANNEL;

export default defineConfig({
  testDir: "tests",
  fullyParallel: true,
  use: {
    baseURL: "http://127.0.0.1:4174/hourending/",
    ...(channel ? { channel } : {}),
  },
  projects: [
    { name: "desktop", use: { viewport: { width: 1440, height: 900 } } },
    { name: "phone", use: { viewport: { width: 390, height: 844 }, hasTouch: true } },
  ],
  webServer: {
    command: "npx vite preview --host 127.0.0.1 --port 4174 --strictPort",
    url: "http://127.0.0.1:4174/hourending/",
    reuseExistingServer: false,
  },
});
