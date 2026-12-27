import { defineConfig } from "astro/config";

const site = process.env.SITE_URL || "https://andres-chirinos.github.io";
const rawBase = (process.env.BASE_PATH || "/").trim() || "/";
const withLead = rawBase.startsWith("/") ? rawBase : `/${rawBase}`;
const base = withLead.endsWith("/") ? withLead : `${withLead}/`;

export default defineConfig({
  site,
  base,
  output: "static",
  trailingSlash: "always",
  build: {
    assets: "_assets",
  },
});
