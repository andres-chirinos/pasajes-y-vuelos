/**
 * Playwright headless Chromium E2E verification suite for «Movilidad» (Astro 5).
 *
 * Verifies all 5 editorial routes across desktop (1440x900) and mobile (390x844):
 * - Pure-Node static server mounted at normalized BASE_PATH on 127.0.0.1:0
 * - HTTP 200, 0 console errors, 0 pageerrors, 0 external network requests, 0 horizontal overflow
 * - Exact 5 single-word nav links + single-word h1/h2/h3/[role="tab"]/.tab-btn
 * - Zero technical jargon & zero snake_case in document.body.innerText
 * - Zero Observable Plot warning icons & zero dist/conocimiento/ route
 * - Interactive flows: Buscar dialog, Bolivia map mode toggle, Chrome 158 single-click sort
 *   ascending -> second click descending (no double-sort), Tarifas tabs, Vuelos filter,
 *   Datos tabs + CSV HTTP 200 + row-detail <dialog>.
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DIST_DIR = path.resolve(__dirname, "../dist");

const rawBase = (process.env.BASE_PATH || "/").trim() || "/";
const withLead = rawBase.startsWith("/") ? rawBase : `/${rawBase}`;
const BASE_PATH = withLead.endsWith("/") ? withLead : `${withLead}/`;

const ROUTES = ["", "territorio/", "tarifas/", "vuelos/", "datos/"];
const EXPECTED_NAV = ["Resumen", "Territorio", "Tarifas", "Vuelos", "Datos"];
const VIEWPORTS = [
  { name: "desktop", width: 1440, height: 900 },
  { name: "mobile", width: 390, height: 844 },
];

const FORBIDDEN_RE =
  /\b(ODKN|OKF|ODCS|Plane\s*[012]|Drift|XKOS|Crosswalk|DuckDB|SQL|Tier\s*[12]|st\/v1|ine-dpa|TLP:CLEAR|SHA-256|RFC-4180|UTF-8|BOM|cuarentena|Datalake|DataMesh|parquet|datapackage|tableschema|OpenAPI|MCP|OBSCD|MEFP|Ministerio\s+de\s+Econom[ií]a|Quarto|Leaflet|Chart\.js|fue_reparado|esquema_taxonomico|codigo_ine|pasajeros\s+estimados|consumo\s+econ[oó]mico|redacted|sidecar)\b|(?<!\S)1:0(?!\S)|\b[a-z]{2,}_[a-z0-9_]+\b/i;

const MIME_TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".csv": "text/csv; charset=utf-8",
  ".svg": "image/svg+xml",
  ".woff2": "font/woff2",
  ".woff": "font/woff",
  ".png": "image/png",
  ".ico": "image/x-icon",
};

function startStaticServer() {
  return new Promise((resolve, reject) => {
    const server = http.createServer((req, res) => {
      const urlPath = decodeURIComponent((req.url || "/").split("?")[0]);
      if (!urlPath.startsWith(BASE_PATH)) {
        res.writeHead(404);
        res.end("Not Found");
        return;
      }

      let rel = urlPath.slice(BASE_PATH.length);
      if (rel === "" || rel.endsWith("/")) {
        rel = `${rel}index.html`;
      }

      const filePath = path.resolve(DIST_DIR, rel);
      if (!filePath.startsWith(DIST_DIR)) {
        res.writeHead(403);
        res.end("Forbidden");
        return;
      }

      fs.stat(filePath, (err, stats) => {
        if (err || !stats.isFile()) {
          res.writeHead(404);
          res.end("Not Found");
          return;
        }
        const ext = path.extname(filePath).toLowerCase();
        res.writeHead(200, {
          "Content-Type": MIME_TYPES[ext] || "application/octet-stream",
        });
        fs.createReadStream(filePath).pipe(res);
      });
    });

    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      resolve({ server, origin: `http://127.0.0.1:${addr.port}` });
    });
  });
}

async function checkVisibleCopy(page, label) {
  const bodyText = await page.evaluate(() => document.body.innerText);
  const match = bodyText.match(FORBIDDEN_RE);
  assert.equal(
    match,
    null,
    `[${label}] Forbidden jargon or snake_case detected in visible text: ${JSON.stringify(match?.[0])}`
  );
}

async function run() {
  assert.ok(fs.existsSync(DIST_DIR), `Missing build directory: ${DIST_DIR}`);
  assert.ok(
    !fs.existsSync(path.join(DIST_DIR, "conocimiento")),
    "Forbidden non-domain route dist/conocimiento/ must not exist"
  );

  const { server, origin } = await startStaticServer();
  const launchOpts = { headless: true };
  if (process.env.CHROME_PATH) {
    launchOpts.executablePath = process.env.CHROME_PATH;
  } else if (fs.existsSync("/usr/bin/google-chrome") && !fs.existsSync(path.join(process.env.HOME || "", ".cache/ms-playwright"))) {
    launchOpts.executablePath = "/usr/bin/google-chrome";
  }

  const browser = await chromium.launch(launchOpts);

  try {
    // 1. Audit all 5 routes x 2 viewports
    for (const vp of VIEWPORTS) {
      const context = await browser.newContext({ viewport: { width: vp.width, height: vp.height } });
      const page = await context.newPage();

      for (const route of ROUTES) {
        const consoleErrors = [];
        const pageErrors = [];
        const externalRequests = [];
        const failedRequests = [];

        const onConsole = (msg) => {
          if (msg.type() === "error") consoleErrors.push(msg.text());
        };
        const onPageError = (err) => pageErrors.push(String(err));
        const onRequest = (req) => {
          const url = req.url();
          if (!url.startsWith(origin) && !url.startsWith("data:") && !url.startsWith("blob:")) {
            externalRequests.push(url);
          }
        };
        const onResponse = (resp) => {
          if (resp.status() >= 400) {
            failedRequests.push(`${resp.status()} ${resp.url()}`);
          }
        };

        page.on("console", onConsole);
        page.on("pageerror", onPageError);
        page.on("request", onRequest);
        page.on("response", onResponse);

        const targetUrl = `${origin}${BASE_PATH}${route}`;
        const response = await page.goto(targetUrl, { waitUntil: "networkidle" });
        assert.equal(response?.status(), 200, `[${vp.name} ${route}] Expected HTTP 200`);

        // Wait briefly for client-side chart/table hydration
        await page.waitForTimeout(250);

        const tag = `${vp.name} /${route}`;
        assert.deepEqual(consoleErrors, [], `[${tag}] Console errors: ${consoleErrors.join("; ")}`);
        assert.deepEqual(pageErrors, [], `[${tag}] Page errors: ${pageErrors.join("; ")}`);
        assert.deepEqual(externalRequests, [], `[${tag}] External requests: ${externalRequests.join("; ")}`);
        assert.deepEqual(failedRequests, [], `[${tag}] Failed HTTP responses: ${failedRequests.join("; ")}`);

        // Zero horizontal overflow
        const overflow = await page.evaluate(() => ({
          scrollWidth: document.documentElement.scrollWidth,
          clientWidth: document.documentElement.clientWidth,
        }));
        assert.ok(
          overflow.scrollWidth <= overflow.clientWidth + 1,
          `[${tag}] Horizontal overflow: scrollWidth=${overflow.scrollWidth} > clientWidth=${overflow.clientWidth}`
        );

        // Exact 5 single-word nav links with zero leading/trailing whitespace in raw textContent
        const navRawTexts = await page.$$eval("header nav a", (els) =>
          els.map((el) => el.textContent ?? "")
        );
        for (const raw of navRawTexts) {
          assert.equal(
            raw,
            raw.trim(),
            `[${tag}] Nav link must not have leading/trailing whitespace: ${JSON.stringify(raw)}`
          );
          assert.ok(!/\s/.test(raw), `[${tag}] Nav link must be 1 word: ${JSON.stringify(raw)}`);
        }
        assert.deepEqual(navRawTexts, EXPECTED_NAV, `[${tag}] Unexpected nav links`);

        // Exactly one main h1 and strict single-word rule on h1, h2, h3, [role="tab"], .tab-btn
        const mainH1Count = await page.$$eval("main h1", (els) => els.length);
        assert.equal(mainH1Count, 1, `[${tag}] Expected exactly 1 main h1`);

        const headingsAndTabs = await page.$$eval('h1, h2, h3, [role="tab"], .tab-btn', (els) =>
          els.map((el) => ({ tag: el.tagName, raw: el.textContent ?? "", text: (el.textContent ?? "").trim() }))
        );
        for (const item of headingsAndTabs) {
          assert.ok(item.text.length > 0, `[${tag}] Empty heading/tab (${item.tag})`);
          assert.equal(
            item.raw,
            item.text,
            `[${tag}] Heading/tab (${item.tag}) must not have leading/trailing whitespace: ${JSON.stringify(item.raw)}`
          );
          assert.ok(!/\s/.test(item.text), `[${tag}] Heading/tab must be 1 word: "${item.text}"`);
        }

        // L3-BUG-09: Every [role="tab"] must have a valid aria-controls pointing to an existing DOM id
        const invalidTabControls = await page.evaluate(() =>
          Array.from(document.querySelectorAll('[role="tab"]'))
            .map((tab) => ({
              id: tab.id || tab.textContent?.trim() || "tab",
              controls: tab.getAttribute("aria-controls"),
              targetExists: Boolean(tab.getAttribute("aria-controls") && document.getElementById(tab.getAttribute("aria-controls"))),
            }))
            .filter((item) => !item.controls || !item.targetExists)
        );
        assert.deepEqual(
          invalidTabControls,
          [],
          `[${tag}] Tabs with missing or dangling aria-controls: ${JSON.stringify(invalidTabControls)}`
        );

        // Zero banned jargon & zero snake_case
        await checkVisibleCopy(page, tag);

        // Zero Observable Plot warning icons
        const plotWarnings = await page.evaluate(() => {
          const warnEls = Array.from(document.querySelectorAll('svg [aria-label*="Warning"], svg title'));
          return warnEls
            .map((el) => (el.getAttribute("aria-label") || el.textContent || "").trim())
            .filter((t) => /warning|scale.*ordinal/i.test(t));
        });
        assert.deepEqual(plotWarnings, [], `[${tag}] Observable Plot warnings: ${plotWarnings.join("; ")}`);

        // Expect SVG presence on visual pages
        if (route !== "datos/") {
          const svgCount = await page.$$eval("main svg", (els) => els.length);
          assert.ok(svgCount >= 1, `[${tag}] Expected at least 1 rendered SVG in <main>`);
        }

        // Regression guard: zero visible [hidden] elements (ensures author CSS never overrides UA [hidden])
        const visibleHidden = await page.evaluate(() =>
          Array.from(document.querySelectorAll("[hidden]"))
            .filter((el) => getComputedStyle(el).display !== "none")
            .map((el) => ({ id: el.id, tag: el.tagName, display: getComputedStyle(el).display }))
        );
        assert.deepEqual(
          visibleHidden,
          [],
          `[${tag}] Elements with [hidden] must have display:none: ${JSON.stringify(visibleHidden)}`
        );

        // On /tarifas/, verify [hidden] filter wraps under BOTH Aéreo and Terrestre tabs at BOTH viewports
        if (route === "tarifas/") {
          const airFilterDisplays = await page.evaluate(() => ({
            air: getComputedStyle(document.getElementById("air-service-filter-wrap")).display,
            busCat: getComputedStyle(document.getElementById("bus-cat-filter-wrap")).display,
            busStatus: getComputedStyle(document.getElementById("bus-status-filter-wrap")).display,
          }));
          assert.notEqual(airFilterDisplays.air, "none", `[${tag} Aéreo] #air-service-filter-wrap must be visible`);
          assert.equal(airFilterDisplays.busCat, "none", `[${tag} Aéreo] #bus-cat-filter-wrap must be hidden`);
          assert.equal(airFilterDisplays.busStatus, "none", `[${tag} Aéreo] #bus-status-filter-wrap must be hidden`);

          await page.click('#tarifas-mode-tabs button[data-tab="terrestre"]');
          await page.waitForTimeout(100);
          const busVisibleHidden = await page.evaluate(() =>
            Array.from(document.querySelectorAll("[hidden]"))
              .filter((el) => getComputedStyle(el).display !== "none")
              .map((el) => ({ id: el.id, tag: el.tagName, display: getComputedStyle(el).display }))
          );
          assert.deepEqual(
            busVisibleHidden,
            [],
            `[${tag} Terrestre] Elements with [hidden] must have display:none: ${JSON.stringify(busVisibleHidden)}`
          );
          const busFilterDisplays = await page.evaluate(() => ({
            air: getComputedStyle(document.getElementById("air-service-filter-wrap")).display,
            busCat: getComputedStyle(document.getElementById("bus-cat-filter-wrap")).display,
            busStatus: getComputedStyle(document.getElementById("bus-status-filter-wrap")).display,
          }));
          assert.equal(busFilterDisplays.air, "none", `[${tag} Terrestre] #air-service-filter-wrap must be hidden`);
          assert.notEqual(busFilterDisplays.busCat, "none", `[${tag} Terrestre] #bus-cat-filter-wrap must be visible`);
          assert.notEqual(
            busFilterDisplays.busStatus,
            "none",
            `[${tag} Terrestre] #bus-status-filter-wrap must be visible`
          );

          // On desktop, also confirm #tarifas-terrestre-table thead is visible once panel is active
          if (vp.name === "desktop") {
            const busTheadDisplay = await page.$eval(
              "#tarifas-terrestre-table thead",
              (el) => getComputedStyle(el).display
            );
            assert.notEqual(
              busTheadDisplay,
              "none",
              `[${tag} Terrestre] #tarifas-terrestre-table thead must be visible on desktop`
            );
          }

          await page.click('#tarifas-mode-tabs button[data-tab="aereo"]');
          await page.waitForTimeout(100);
        }

        // Regression guard: on desktop 1440x900, ALL visible sortable tables must have visible <thead> and sort buttons
        if (vp.name === "desktop") {
          const hiddenDesktopTheads = await page.evaluate(() => {
            const bad = [];
            for (const table of document.querySelectorAll("table")) {
              if (!table.querySelector('button[command="--sort"]')) continue;
              if (table.closest("[hidden]")) continue;
              const thead = table.querySelector("thead");
              const theadDisplay = thead ? getComputedStyle(thead).display : "missing";
              const btn = table.querySelector('thead button[command="--sort"]');
              const rect = btn ? btn.getBoundingClientRect() : { width: 0, height: 0 };
              if (theadDisplay === "none" || rect.width <= 0 || rect.height <= 0) {
                bad.push({ id: table.id, theadDisplay, btnWidth: rect.width, btnHeight: rect.height });
              }
            }
            return bad;
          });
          assert.deepEqual(
            hiddenDesktopTheads,
            [],
            `[${tag}] Sortable table <thead>/buttons collapsed on desktop: ${JSON.stringify(hiddenDesktopTheads)}`
          );
        }

        page.off("console", onConsole);
        page.off("pageerror", onPageError);
        page.off("request", onRequest);
        page.off("response", onResponse);
      }

      await context.close();
    }

    // 2. Interactive behavioral tests on desktop (L3-BUG-05..09, L3-TEST-01..03)
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await ctx.newPage();
    const XSS_PAYLOAD = '<img src=x onerror="window.__xss=1">';

    // 2a. Global Buscar <dialog> (/ shortcut, input/select suppression, XSS, no-match, Escape) + Resumen sort
    await page.goto(`${origin}${BASE_PATH}`, { waitUntil: "networkidle" });
    await page.waitForSelector("#top-rutas-body tr");

    // L3-R2-BUG-01: #kpi-mediana-terrestre-note must report terrestrial-only priced/unpriced counts summing to total terrestrial frequencies
    const resumenJson = await (await page.request.get(`${origin}${BASE_PATH}data/resumen.json`)).json();
    const tarifasJson = await (await page.request.get(`${origin}${BASE_PATH}data/tarifas.json`)).json();
    const homeKpis = await page.evaluate(() => ({
      freqNote: (document.getElementById("kpi-frecuencias-note")?.textContent || "").trim(),
      busNote: (document.getElementById("kpi-mediana-terrestre-note")?.textContent || "").trim(),
      cobertura: (document.getElementById("kpi-cobertura")?.textContent || "").trim(),
    }));
    const parseDigits = (s) => Number(String(s).replace(/[^\d]/g, ""));
    const terrMatch = homeKpis.freqNote.match(/([\d.,\s]+)\s+terrestres/i);
    const busNoteMatch = homeKpis.busNote.match(/([\d.,\s]+)\s+con tarifa\s*·\s*([\d.,\s]+)\s+sin tarifa/i);
    assert.ok(terrMatch, `Unexpected #kpi-frecuencias-note format: ${homeKpis.freqNote}`);
    assert.ok(busNoteMatch, `Unexpected #kpi-mediana-terrestre-note format: ${homeKpis.busNote}`);
    const totalBusFreq = parseDigits(terrMatch[1]);
    const busPricedCount = parseDigits(busNoteMatch[1]);
    const busUnpricedCount = parseDigits(busNoteMatch[2]);
    assert.equal(
      busPricedCount,
      resumenJson.kpis.frecuencias_terrestres_con_tarifa,
      `L3-R2-BUG-01: #kpi-mediana-terrestre-note priced (${busPricedCount}) != resumen.kpis.frecuencias_terrestres_con_tarifa (${resumenJson.kpis.frecuencias_terrestres_con_tarifa})`
    );
    assert.equal(
      busUnpricedCount,
      resumenJson.kpis.frecuencias_terrestres_sin_tarifa,
      `L3-R2-BUG-01: #kpi-mediana-terrestre-note unpriced (${busUnpricedCount}) != resumen.kpis.frecuencias_terrestres_sin_tarifa (${resumenJson.kpis.frecuencias_terrestres_sin_tarifa})`
    );
    assert.equal(
      busPricedCount + busUnpricedCount,
      totalBusFreq,
      `L3-R2-BUG-01: Terrestrial priced (${busPricedCount}) + unpriced (${busUnpricedCount}) != total terrestrial (${totalBusFreq})`
    );
    assert.equal(
      busPricedCount,
      tarifasJson.resumen.terrestre.con_tarifa,
      `L3-R2-BUG-01: / terrestrial priced (${busPricedCount}) != /tarifas/ (${tarifasJson.resumen.terrestre.con_tarifa})`
    );
    assert.equal(
      busUnpricedCount,
      tarifasJson.resumen.terrestre.sin_tarifa,
      `L3-R2-BUG-01: / terrestrial unpriced (${busUnpricedCount}) != /tarifas/ (${tarifasJson.resumen.terrestre.sin_tarifa})`
    );

    // Direct "/" shortcut opens #search-dialog
    await page.keyboard.press("/");
    assert.equal(await page.$eval("#search-dialog", (d) => d.open), true, 'Direct "/" shortcut did not open Buscar dialog');
    await page.fill("#global-search-input", "Santa Cruz");
    await page.waitForTimeout(150);
    const searchCount = await page.$$eval("#search-results li", (els) => els.length);
    assert.ok(searchCount >= 1, "Buscar dialog returned 0 results for Santa Cruz");
    await checkVisibleCopy(page, "Buscar dialog");

    // No-match query shows "Sin coincidencias"
    await page.fill("#global-search-input", "zzz_sin_resultados_999");
    await page.waitForTimeout(150);
    assert.equal(await page.$$eval("#search-results li", (els) => els.length), 0, "Expected 0 results for no-match query");
    const noMatchStatus = await page.$eval("#search-status", (el) => el.textContent || "");
    assert.match(noMatchStatus, /Sin coincidencias/i, `Expected "Sin coincidencias", got: ${noMatchStatus}`);

    // L3-TEST-01: XSS payload in global search input
    await page.fill("#global-search-input", XSS_PAYLOAD);
    await page.waitForTimeout(150);
    const searchXss = await page.evaluate(() => ({
      flag: window.__xss,
      imgs: document.querySelectorAll('img[src="x"]').length,
    }));
    assert.equal(searchXss.flag, undefined, "XSS executed via #global-search-input");
    assert.equal(searchXss.imgs, 0, "Injected <img> found after #global-search-input XSS probe");

    // Escape closes #search-dialog
    await page.keyboard.press("Escape");
    assert.equal(await page.$eval("#search-dialog", (d) => d.open), false, "Escape did not close Buscar dialog");

    // Button click open/close still works
    await page.click("#open-search-btn");
    assert.equal(await page.$eval("#search-dialog", (d) => d.open), true, "Buscar button did not open dialog");
    await page.click("#search-dialog [data-close-dialog]");
    assert.equal(await page.$eval("#search-dialog", (d) => d.open), false, "Buscar close button did not close dialog");

    // Verify single-click numeric sort -> ascending, second click -> descending + actual DOM order + role="status"
    const freqHeaderBtn = '#top-rutas-table thead th:nth-child(4) button[command="--sort"]';
    await page.click(freqHeaderBtn);
    assert.equal(
      await page.$eval("#top-rutas-table thead th:nth-child(4)", (th) => th.getAttribute("aria-sort")),
      "ascending",
      "First click on sortable column must set aria-sort='ascending' (double-sort guard)"
    );
    const freqAsc = await page.$$eval("#top-rutas-body tr td:nth-child(4)", (els) =>
      els.map((td) => Number(td.dataset.value))
    );
    for (let i = 1; i < freqAsc.length; i++) {
      assert.ok(freqAsc[i - 1] <= freqAsc[i], `Numeric ascending sort broken: ${JSON.stringify(freqAsc)}`);
    }
    const statusAsc = await page.$eval('#top-rutas-table + p[role="status"]', (el) => el.textContent || "");
    assert.match(statusAsc, /ascendente/i, `Expected ascendente announcement, got: ${statusAsc}`);

    await page.click(freqHeaderBtn);
    assert.equal(
      await page.$eval("#top-rutas-table thead th:nth-child(4)", (th) => th.getAttribute("aria-sort")),
      "descending",
      "Second click on sortable column must toggle to aria-sort='descending'"
    );
    const freqDesc = await page.$$eval("#top-rutas-body tr td:nth-child(4)", (els) =>
      els.map((td) => Number(td.dataset.value))
    );
    for (let i = 1; i < freqDesc.length; i++) {
      assert.ok(freqDesc[i - 1] >= freqDesc[i], `Numeric descending sort broken: ${JSON.stringify(freqDesc)}`);
    }
    const statusDesc = await page.$eval('#top-rutas-table + p[role="status"]', (el) => el.textContent || "");
    assert.match(statusDesc, /descendente/i, `Expected descendente announcement, got: ${statusDesc}`);

    // Spanish accent Collator sort on Ruta text column
    await page.click('#top-rutas-table thead th:nth-child(1) button[command="--sort"]');
    const rutaAsc = await page.$$eval("#top-rutas-body tr th", (els) => els.map((th) => (th.textContent || "").trim()));
    const esCollator = new Intl.Collator("es-BO", { numeric: true, sensitivity: "base" });
    for (let i = 1; i < rutaAsc.length; i++) {
      assert.ok(
        esCollator.compare(rutaAsc[i - 1], rutaAsc[i]) <= 0,
        `Spanish collator ascending sort broken: ${rutaAsc[i - 1]} > ${rutaAsc[i]}`
      );
    }

    // Also verify #top-operadores-table on desktop is directly clickable and sorts asc -> desc
    const opFreqHeaderBtn = '#top-operadores-table thead th:nth-child(3) button[command="--sort"]';
    await page.click(opFreqHeaderBtn);
    assert.equal(
      await page.$eval("#top-operadores-table thead th:nth-child(3)", (th) => th.getAttribute("aria-sort")),
      "ascending",
      "First click on #top-operadores-table sortable column must set aria-sort='ascending'"
    );
    await page.click(opFreqHeaderBtn);
    assert.equal(
      await page.$eval("#top-operadores-table thead th:nth-child(3)", (th) => th.getAttribute("aria-sort")),
      "descending",
      "Second click on #top-operadores-table sortable column must toggle to aria-sort='descending'"
    );

    // 2b. /territorio/ — 9 map polygons + keyboard focus preservation (L3-BUG-07) + tablist roving (L3-TEST-02) + active coverage (L3-R2-BUG-02)
    await page.goto(`${origin}${BASE_PATH}territorio/`, { waitUntil: "networkidle" });
    await page.waitForSelector(".map-dept");
    const territorioJson = await (await page.request.get(`${origin}${BASE_PATH}data/territorio.json`)).json();
    const expectedActiveDepts = territorioJson.departamentos.filter(
      (d) => (Number(d.frecuencias_total) || 0) > 0 || (Number(d.frecuencias_destino) || 0) > 0
    ).length;
    const expectedDeptsText = `${expectedActiveDepts} / ${territorioJson.departamentos.length}`;
    const terrKpiDepts = await page.$eval("#terr-kpi-depts", (el) => (el.textContent || "").trim());
    assert.equal(
      terrKpiDepts,
      expectedDeptsText,
      `L3-R2-BUG-02: #terr-kpi-depts (${terrKpiDepts}) != active departments (${expectedDeptsText})`
    );
    assert.equal(
      terrKpiDepts,
      homeKpis.cobertura,
      `L3-R2-BUG-02: /territorio/ #terr-kpi-depts (${terrKpiDepts}) != / #kpi-cobertura (${homeKpis.cobertura})`
    );
    assert.equal(await page.$$eval(".map-dept", (els) => els.length), 9, "Expected 9 department polygons");
    assert.equal(await page.$$eval("#dept-table-body tr", (els) => els.length), 9, "Expected 9 department table rows");
    const arcsAll = await page.$$eval(".map-arc", (els) => els.length);

    // Roving keyboard navigation on #map-mode-tabs
    await page.focus('#map-mode-tabs button[data-tab="todos"]');
    await page.keyboard.press("ArrowRight");
    assert.equal(
      await page.evaluate(() => document.activeElement?.getAttribute("data-tab")),
      "aereo",
      "ArrowRight on #map-mode-tabs must focus and activate aereo"
    );
    const arcsAir = await page.$$eval(".map-arc", (els) => els.length);

    await page.keyboard.press("End");
    assert.equal(
      await page.evaluate(() => document.activeElement?.getAttribute("data-tab")),
      "terrestre",
      "End on #map-mode-tabs must focus and activate terrestre"
    );
    const arcsBus = await page.$$eval(".map-arc", (els) => els.length);

    await page.keyboard.press("ArrowLeft");
    assert.equal(
      await page.evaluate(() => document.activeElement?.getAttribute("data-tab")),
      "aereo",
      "ArrowLeft on #map-mode-tabs must focus and activate aereo"
    );
    await page.keyboard.press("Home");
    assert.equal(
      await page.evaluate(() => document.activeElement?.getAttribute("data-tab")),
      "todos",
      "Home on #map-mode-tabs must focus and activate todos"
    );
    assert.ok(arcsAir > 0 && arcsBus > 0 && arcsAll === arcsAir + arcsBus, "Map mode toggle arc counts mismatch");

    // L3-BUG-07: Keyboard Enter on .map-dept[data-code="02"] retains focus and updates detail subtitle
    await page.focus('.map-dept[data-code="02"]');
    await page.keyboard.press("Enter");
    const afterDeptEnter = await page.evaluate(() => ({
      code: document.activeElement?.getAttribute("data-code"),
      sub: document.getElementById("dept-detail-subtitle")?.textContent || "",
    }));
    assert.equal(afterDeptEnter.code, "02", "Focus dropped from .map-dept[data-code='02'] after Enter");
    assert.match(afterDeptEnter.sub, /La Paz/i, `Detail subtitle did not update to La Paz: ${afterDeptEnter.sub}`);

    // L3-BUG-07: #dept-table-body tr has tabindex="0" and activates via Enter
    const firstRowTabIndex = await page.$eval("#dept-table-body tr:first-child", (tr) => tr.getAttribute("tabindex"));
    assert.equal(firstRowTabIndex, "0", "#dept-table-body tr must have tabindex='0'");
    const firstRowDept = await page.$eval("#dept-table-body tr:first-child th", (th) => (th.textContent || "").trim());
    await page.focus("#dept-table-body tr:first-child");
    await page.keyboard.press("Enter");
    const subAfterRowEnter = await page.$eval("#dept-detail-subtitle", (el) => el.textContent || "");
    assert.ok(
      subAfterRowEnter.includes(firstRowDept),
      `Expected detail subtitle to include ${firstRowDept}, got: ${subAfterRowEnter}`
    );
    await checkVisibleCopy(page, "territorio interactive");

    // 2c. /tarifas/ — roving tabs + Sin categoría option + L3-BUG-05 stale aria-sort clearing + "/" suppressed in <select>
    await page.goto(`${origin}${BASE_PATH}tarifas/`, { waitUntil: "networkidle" });
    await page.waitForSelector("#tarifas-aereo-body tr");

    // "/" while focused in <select> must NOT open #search-dialog
    await page.focus("#air-service-filter");
    await page.keyboard.press("/");
    assert.equal(
      await page.$eval("#search-dialog", (d) => d.open),
      false,
      '"/" shortcut must be suppressed when focused inside <select>'
    );

    // L3-BUG-05 on /tarifas/ aéreo: sort then change filter -> aria-sort must clear
    await page.click('#tarifas-aereo-table thead th:nth-child(4) button[command="--sort"]');
    assert.equal(
      await page.$eval("#tarifas-aereo-table thead th:nth-child(4)", (th) => th.getAttribute("aria-sort")),
      "ascending"
    );
    await page.selectOption("#air-service-filter", "directo");
    assert.equal(
      await page.$$eval("#tarifas-aereo-table thead th[aria-sort]", (els) => els.length),
      0,
      "L3-BUG-05: Stale aria-sort remained on #tarifas-aereo-table after filter change"
    );
    await page.selectOption("#air-service-filter", "todos");

    // Roving keyboard navigation on #tarifas-mode-tabs
    await page.focus("#tab-aereo");
    await page.keyboard.press("ArrowRight");
    assert.equal(
      await page.evaluate(() => document.activeElement?.id),
      "tab-terrestre",
      "ArrowRight on #tarifas-mode-tabs must focus #tab-terrestre"
    );
    await page.waitForSelector("#tarifas-terrestre-body tr");
    const busVisible = await page.$eval("#panel-terrestre", (el) => !el.hidden);
    assert.equal(busVisible, true, "Terrestre tab panel should be visible after ArrowRight");

    // L3-BUG-09: #bus-cat-filter includes "Sin categoría"
    const busCatOptions = await page.$$eval("#bus-cat-filter option", (opts) => opts.map((o) => o.value));
    assert.ok(busCatOptions.includes("Sin categoría"), 'Missing "Sin categoría" option in #bus-cat-filter');

    await checkVisibleCopy(page, "tarifas terrestre tab");
    await page.click('#tarifas-terrestre-table thead th:nth-child(4) button[command="--sort"]');
    assert.equal(
      await page.$eval("#tarifas-terrestre-table thead th:nth-child(4)", (th) => th.getAttribute("aria-sort")),
      "ascending",
      "Tarifas terrestrial table sort failed"
    );
    // L3-BUG-05 on /tarifas/ terrestre: change category filter -> aria-sort must clear
    await page.selectOption("#bus-cat-filter", "Cama");
    assert.equal(
      await page.$$eval("#tarifas-terrestre-table thead th[aria-sort]", (els) => els.length),
      0,
      "L3-BUG-05: Stale aria-sort remained on #tarifas-terrestre-table after filter change"
    );

    // 2d. /vuelos/ — Airport/op/status/search filters + L3-BUG-05 stale aria-sort clearing + XSS probe
    await page.goto(`${origin}${BASE_PATH}vuelos/`, { waitUntil: "networkidle" });
    await page.waitForSelector("#vuelos-tablero-body tr");
    const beforeRows = await page.$$eval("#vuelos-tablero-body tr", (els) => els.length);

    // L3-BUG-05 on /vuelos/: sort Aerolínea then change status filter -> aria-sort must clear
    await page.click('#vuelos-tablero-table thead th:nth-child(4) button[command="--sort"]');
    assert.equal(
      await page.$eval("#vuelos-tablero-table thead th:nth-child(4)", (th) => th.getAttribute("aria-sort")),
      "ascending"
    );
    await page.selectOption("#vuelos-status-filter", "todos");
    assert.equal(
      await page.$$eval("#vuelos-tablero-table thead th[aria-sort]", (els) => els.length),
      0,
      "L3-BUG-05: Stale aria-sort remained on #vuelos-tablero-table after filter change"
    );
    const afterAllRows = await page.$$eval("#vuelos-tablero-body tr", (els) => els.length);
    assert.ok(afterAllRows >= beforeRows, "Switching Vuelos filter to todos should not reduce rows");

    // Exercise airport, operation, and search-input filters + "/" suppression inside <input>
    const airportOpts = await page.$$eval("#vuelos-airport-filter option", (opts) => opts.map((o) => o.value));
    assert.ok(airportOpts.length >= 2, "Expected airport filter options on /vuelos/");
    await page.selectOption("#vuelos-airport-filter", airportOpts[1]);
    await page.selectOption("#vuelos-op-filter", "Salida");
    await page.selectOption("#vuelos-airport-filter", "todos");
    await page.selectOption("#vuelos-op-filter", "todas");

    await page.focus("#vuelos-search-input");
    await page.keyboard.press("/");
    assert.equal(
      await page.$eval("#search-dialog", (d) => d.open),
      false,
      '"/" shortcut must be suppressed when focused inside <input>'
    );

    // L3-TEST-01: XSS probe in #vuelos-search-input
    await page.fill("#vuelos-search-input", XSS_PAYLOAD);
    await page.waitForTimeout(100);
    const vuelosXss = await page.evaluate(() => ({
      flag: window.__xss,
      imgs: document.querySelectorAll('img[src="x"]').length,
    }));
    assert.equal(vuelosXss.flag, undefined, "XSS executed via #vuelos-search-input");
    assert.equal(vuelosXss.imgs, 0, "Injected <img> found after #vuelos-search-input XSS probe");
    await page.fill("#vuelos-search-input", "");
    await checkVisibleCopy(page, "vuelos filtered");

    // 2e. /datos/ — 4 tabs (roving keyboard) + CSV HTTP 200 & cell jargon scan + XSS + row-detail <dialog> + L3-BUG-06
    await page.goto(`${origin}${BASE_PATH}datos/`, { waitUntil: "networkidle" });
    await page.waitForSelector("#datos-table-body tr");

    const csvLinks = await page.$$eval(".download-card a[download]", (els) =>
      els.map((a) => a.getAttribute("href"))
    );
    assert.equal(csvLinks.length, 4, "Expected exactly 4 thematic CSV download links");
    for (const href of csvLinks) {
      const resp = await page.request.get(`${origin}${href}`);
      assert.equal(resp.status(), 200, `CSV download failed (${resp.status()}): ${href}`);
      const csvText = await resp.text();
      assert.ok(!csvText.startsWith("\ufeff"), `BOM detected in ${href}`);
      assert.ok(!csvText.includes("\r"), `CR/CRLF detected in ${href}`);
      const csvMatch = csvText.match(FORBIDDEN_RE);
      assert.equal(
        csvMatch,
        null,
        `L3-TEST-03: Forbidden jargon/snake_case in CSV ${href}: ${JSON.stringify(csvMatch?.[0])}`
      );
    }

    // Roving keyboard on #datos-tabs
    await page.focus("#tab-datos-pasajes");
    await page.keyboard.press("ArrowRight");
    assert.equal(await page.evaluate(() => document.activeElement?.id), "tab-datos-vuelos");
    await page.keyboard.press("End");
    assert.equal(await page.evaluate(() => document.activeElement?.id), "tab-datos-bandas");
    await page.keyboard.press("Home");
    assert.equal(await page.evaluate(() => document.activeElement?.id), "tab-datos-pasajes");

    for (const tab of ["vuelos", "aereo", "bandas", "pasajes"]) {
      await page.click(`#datos-tabs button[data-tab="${tab}"]`);
      await page.waitForTimeout(150);
      const rowCount = await page.$$eval("#datos-table-body tr", (els) => els.length);
      assert.ok(rowCount >= 1, `/datos/ tab ${tab} rendered 0 rows`);
      await checkVisibleCopy(page, `datos tab ${tab}`);
    }

    // L3-TEST-01: XSS probe in #datos-filter-input
    await page.fill("#datos-filter-input", XSS_PAYLOAD);
    await page.waitForTimeout(100);
    const datosXss = await page.evaluate(() => ({
      flag: window.__xss,
      imgs: document.querySelectorAll('img[src="x"]').length,
    }));
    assert.equal(datosXss.flag, undefined, "XSS executed via #datos-filter-input");
    assert.equal(datosXss.imgs, 0, "Injected <img> found after #datos-filter-input XSS probe");
    await page.fill("#datos-filter-input", "");
    await page.waitForSelector("#datos-table-body tr");

    // Confirm no double-sort after multiple tab switches on /datos/
    await page.click('#datos-preview-table thead th:nth-child(1) button[command="--sort"]');
    assert.equal(
      await page.$eval("#datos-preview-table thead th:nth-child(1)", (th) => th.getAttribute("aria-sort")),
      "ascending",
      "/datos/ sort after tab switches must be ascending on first click"
    );

    // Click first row -> open detail <dialog> -> L3-BUG-06: "/" must NOT stack #search-dialog -> close
    await page.click("#datos-table-body tr:first-child");
    assert.equal(await page.$eval("#row-detail-dialog", (d) => d.open), true, "Row detail dialog did not open");
    await page.keyboard.press("/");
    assert.equal(
      await page.$eval("#search-dialog", (d) => d.open),
      false,
      'L3-BUG-06: Pressing "/" while #row-detail-dialog is open must NOT stack #search-dialog'
    );
    assert.equal(await page.$eval("#row-detail-dialog", (d) => d.open), true, "#row-detail-dialog should remain open");
    await checkVisibleCopy(page, "datos row detail dialog");
    await page.click("#row-detail-close");
    assert.equal(await page.$eval("#row-detail-dialog", (d) => d.open), false, "Row detail dialog did not close");

    // L3-TEST-03: If co-published knowledge/ exists in dist/, verify .odkn/ dotfiles & .nojekyll HTTP 200
    if (fs.existsSync(path.join(DIST_DIR, "knowledge"))) {
      const copublishedPaths = [
        "knowledge/.odkn/drift/_run.json",
        "knowledge/.odkn/access/datasets/vuelos_fids.access.json",
        "knowledge/.odkn/policy/datasets/vuelos_fids.policy.json",
      ];
      if (fs.existsSync(path.join(DIST_DIR, ".nojekyll"))) {
        copublishedPaths.push(".nojekyll");
      }
      for (const relPath of copublishedPaths) {
        const resp = await page.request.get(`${origin}${BASE_PATH}${relPath}`);
        assert.equal(resp.status(), 200, `Co-published ODKN asset failed (${resp.status()}): ${relPath}`);
      }
    }

    await ctx.close();

    // 3. L3-TEST-02: Forced-colors mode across all 5 routes
    const fcCtx = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      forcedColors: "active",
    });
    const fcPage = await fcCtx.newPage();
    for (const route of ROUTES) {
      const fcErrors = [];
      const onErr = (err) => fcErrors.push(String(err));
      const onCon = (msg) => {
        if (msg.type() === "error") fcErrors.push(msg.text());
      };
      fcPage.on("pageerror", onErr);
      fcPage.on("console", onCon);
      const resp = await fcPage.goto(`${origin}${BASE_PATH}${route}`, { waitUntil: "networkidle" });
      assert.equal(resp?.status(), 200, `[forcedColors /${route}] Expected HTTP 200`);
      await fcPage.waitForTimeout(150);
      const overflow = await fcPage.evaluate(() => ({
        sw: document.documentElement.scrollWidth,
        cw: document.documentElement.clientWidth,
      }));
      assert.ok(overflow.sw <= overflow.cw + 1, `[forcedColors /${route}] Overflow: ${overflow.sw} > ${overflow.cw}`);
      assert.deepEqual(fcErrors, [], `[forcedColors /${route}] Errors: ${fcErrors.join("; ")}`);
      fcPage.off("pageerror", onErr);
      fcPage.off("console", onCon);
    }
    await fcCtx.close();

    // 4. L3-TEST-02: Mobile touch (390x844, hasTouch: true) console errors + Buscar dialog + Escape
    const mobCtx = await browser.newContext({
      viewport: { width: 390, height: 844 },
      hasTouch: true,
    });
    const mobPage = await mobCtx.newPage();
    const mobErrors = [];
    mobPage.on("pageerror", (err) => mobErrors.push(String(err)));
    mobPage.on("console", (msg) => {
      if (msg.type() === "error") mobErrors.push(msg.text());
    });
    await mobPage.goto(`${origin}${BASE_PATH}`, { waitUntil: "networkidle" });
    await mobPage.tap("#open-search-btn");
    assert.equal(await mobPage.$eval("#search-dialog", (d) => d.open), true, "Mobile tap did not open #search-dialog");
    await mobPage.keyboard.press("Escape");
    assert.equal(await mobPage.$eval("#search-dialog", (d) => d.open), false, "Mobile Escape did not close #search-dialog");
    assert.deepEqual(mobErrors, [], `[mobile touch] Console/page errors: ${mobErrors.join("; ")}`);
    await mobCtx.close();

    console.log(
      `PASS: Verified ${ROUTES.length} routes x ${VIEWPORTS.length} viewports + interactive, forced-colors, and mobile-touch flows at BASE_PATH=${BASE_PATH}`
    );
  } finally {
    await browser.close();
    server.close();
  }
}

run().catch((err) => {
  console.error("VERIFY FAILED:", err);
  process.exit(1);
});
